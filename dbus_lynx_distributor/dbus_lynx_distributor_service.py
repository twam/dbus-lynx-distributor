from gi.repository import GLib
from vedbus import VeDbusService
from dbus import SystemBus
from dataclasses import dataclass
from typing import Callable, Optional, Union, Type
import logging
from usb.core import USBError
from pyftdi.ftdi import FtdiError


@dataclass
class ServicePath:
    dbus_path: str
    dbus_gettextcallback: Optional[Callable[[str, Union[int, str, float]], bool]] = None
    dbus_initialvalue: Union[int, str, float] = None
    dbus_writeable: bool = False
    dbus_valuetype: Type = None
    config_key: Optional[str] = None
    config_invert_key: Optional[str] = None


class DbusLynxDistributorService:
    def __init__(
        self,
        *,
        service_name ,
        device_instance,
        ftdi,
        config,
        on_error: Callable[[], None],
        product_name = 'Lynx Distributor',
        custom_name = 'Lynx Distributor',
        connection='USB<->I2C',
    ):

        self._ftdi = ftdi
        self._config = config
        self._on_error = on_error
        self._update_failed = False
        # Consecutive polls without an answer per distributor. A single missed poll is usually a glitch on the bus,
        # so "connection lost" is only reported after this many polls in a row.
        self._failed_polls = {distributor: 0 for distributor in 'ABCD'}
        self._connection_lost_polls = max(1, self._config.getint(f'ftdi:{self._ftdi.serial_number}', 'connection_lost_polls', fallback=3))

        self._dbusservice = VeDbusService(servicename=service_name, bus=SystemBus(private=True), register=False)

        from . import __version__

        # Create the management objects, as specified in the ccgx dbus-api document
        self._dbusservice.add_path('/Mgmt/ProcessName', __name__)
        self._dbusservice.add_path('/Mgmt/ProcessVersion', __version__)
        self._dbusservice.add_path('/Mgmt/Connection', connection)

        # Create the mandatory objects
        self._dbusservice.add_path('/ProductName', product_name)
        self._dbusservice.add_path('/CustomName', self._config_get('name', custom_name))
        self._dbusservice.add_path('/DeviceInstance', device_instance)
        self._dbusservice.add_path('/ProductId', 0xFFFF)
        self._dbusservice.add_path('/Serial', self._ftdi.serial_number)
        self._dbusservice.add_path('/FirmwareVersion', '')
        self._dbusservice.add_path('/HardwareVersion', '')

        self._dbusservice.add_path('/Connected', 1)

        self._dbusservice.add_path('/NrOfDistributors', 4)

        for distributor in ['A', 'B', 'C', 'D']:
            self._dbusservice.add_path(f'/Distributor/{distributor}/Status', None) # <= 0=Not available, 1=Connected, 2=No bus power, 3=Communications Lost
            self._dbusservice.add_path(f'/Distributor/{distributor}/Alarms/ConnectionLost', None) # <= 0=Ok, 2=Alarm
            for fuse in range(4):
                fuse_index = 3 - fuse if self._config_getboolean('mounted_upside_down', False) else fuse
                self._dbusservice.add_path(f'/Distributor/{distributor}/Fuse/{fuse_index}/Name', self._config_get(f'distributor{distributor}Fuse{fuse}Name', None)) # <= UTF-8 string, limited to 16 bytes in firmware
                self._dbusservice.add_path(f'/Distributor/{distributor}/Fuse/{fuse_index}/Status', None) # <= 0=Not available, 1=Not used, 2=Ok, 3=Blown
                self._dbusservice.add_path(f'/Distributor/{distributor}/Fuse/{fuse_index}/Alarms/Blown', None)  # <= 0=Ok, 2=Alarm

        self._dbusservice.register()
        self._ftdi.init_i2c(frequency=self._config.getfloat(f'ftdi:{self._ftdi.serial_number}', 'i2c_frequency', fallback=None))

        self._update()
        GLib.timeout_add(2000, self._update)

    def __del__(self):
        print('Good Bye')

    def _config_get(self, option, fallback):
        return self._config.get(f'ftdi:{self._ftdi.serial_number}', option, fallback=fallback)

    def _config_getboolean(self, option, fallback):
        return self._config.getboolean(f'ftdi:{self._ftdi.serial_number}', option, fallback=fallback)

    def _update(self):
        try:
            for lynx in range(4):
                distributor = chr(ord('A') + lynx)
                address = 0x08 + lynx

                available = self._ftdi.send_addr_and_check_ack(address)
                # A distributor can acknowledge its address but still return no status byte, e.g. after a glitch on
                # the bus. Treat that like no answer for this poll: raising here restarts the service, and after a
                # restart the distributors stay unresponsive until the Cerbo GX is rebooted.
                state = self._ftdi.read_byte_and_send_nak(address) if available else None
                if available and state is None:
                    logging.warning(f"Distributor {distributor} acknowledged its address but returned no status.")

                installed = self._config_getboolean(f'distributor{distributor}Installed', False)

                if state is None:
                    self._failed_polls[distributor] += 1
                    # Keep the last state until the distributor missed enough polls in a row. Without a previous state
                    # (e.g. right after the start) report it at once.
                    if self._failed_polls[distributor] < self._connection_lost_polls and self._dbusservice[f'/Distributor/{distributor}/Status'] is not None:
                        continue
                    if installed and self._failed_polls[distributor] == self._connection_lost_polls:
                        logging.warning(f"Distributor {distributor} didn't answer {self._connection_lost_polls} polls in a row, reporting connection lost.")
                    self._dbusservice[f'/Distributor/{distributor}/Status'] = 3 if installed else 0
                    self._dbusservice[f'/Distributor/{distributor}/Alarms/ConnectionLost'] = 2 if installed else 0
                else:
                    if installed and self._failed_polls[distributor] >= self._connection_lost_polls:
                        logging.info(f"Distributor {distributor} answers again.")
                    self._failed_polls[distributor] = 0
                    no_bus_power = (state & 0b00000010)

                    self._dbusservice[f'/Distributor/{distributor}/Status'] = 2 if no_bus_power else 1
                    self._dbusservice[f'/Distributor/{distributor}/Alarms/ConnectionLost'] = 0

                    for fuse in range(4):
                        fuse_index = 3 - fuse if self._config_getboolean('mounted_upside_down', False) else fuse
                        fuse_installed = self._config_getboolean(f'distributor{distributor}Fuse{fuse}Installed', True)
                        fuse_blown = (state & (0b00010000 << fuse))

                        if fuse_installed is False:
                            self._dbusservice[f'/Distributor/{distributor}/Fuse/{fuse_index}/Status'] = 1
                            self._dbusservice[f'/Distributor/{distributor}/Fuse/{fuse_index}/Alarms/Blown'] = 0
                        else:
                            if no_bus_power:
                                self._dbusservice[f'/Distributor/{distributor}/Fuse/{fuse_index}/Status'] = 0
                                self._dbusservice[f'/Distributor/{distributor}/Fuse/{fuse_index}/Alarms/Blown'] = 0
                            else:
                                if fuse_blown:
                                    self._dbusservice[f'/Distributor/{distributor}/Fuse/{fuse_index}/Status'] = 3
                                    self._dbusservice[f'/Distributor/{distributor}/Fuse/{fuse_index}/Alarms/Blown'] = 2
                                else:
                                    self._dbusservice[f'/Distributor/{distributor}/Fuse/{fuse_index}/Status'] = 2
                                    self._dbusservice[f'/Distributor/{distributor}/Fuse/{fuse_index}/Alarms/Blown'] = 0

        except (USBError, FtdiError):
            # The adapter has been unplugged. Stop polling and let the
            # application decide how to recover (it exits, so daemontools
            # restarts the service, which then waits for the adapter again).
            logging.exception(f"Communication with device {self._ftdi.serial_number} failed.")
            self._on_error()
            return False
        except Exception:
            # Anything else keeps polling: a restart of the service leaves the
            # distributors unresponsive until the Cerbo GX is rebooted. Log
            # only the first failure of a series.
            if not self._update_failed:
                logging.exception(f"Updating device {self._ftdi.serial_number} failed, retrying on every poll.")
            self._update_failed = True
            return True

        if self._update_failed:
            logging.info(f"Updating device {self._ftdi.serial_number} works again.")
        self._update_failed = False
        return True
