dbus-lynx-distributor
===

A Venus OS 'plugin' to read out Victron's [Lynx Distributor](https://www.victronenergy.de/dc-distribution-systems/lynx-distributor) without a [Lynx Smart BMS](https://www.victronenergy.de/battery-management-systems/lynx-smart-bms). It requires custom adapter hardware (see below) and emulates a battery (without SoC, ...) on DBUS just providing the distributor information.

*Disclaimer*

This plugin comes without any guarantees or warranties. Use it at your own risk. I only tested it on my hardware setup.

## Hardware

### Background

The Lynx Distributor has an RJ10 connector for daisy-chaining distributors and connecting them to a Lynx Smart BMS. According to the [manual](https://www.victronenergy.com/upload/documents/Lynx_Distributor/24531-Lynx_Distributor_Manual-pdf-en.pdf), section 3.3, the PCB can also be used without data transfer by providing 5 V.

I reverse engineered the data communication on pins 2 and 3 of the connector and came to the following conclusions:

It's an [I²C](https://de.wikipedia.org/wiki/I²C) interface. The cable has the following mapping:

```
Pin 1 - yellow - 5V
Pin 2 - green - SDA
Pin 3 - red - SCL
Pin 4 - black - GND
```

Pull-up resistors (I used 10 kΩ) to 5V are required on SDA/SCL.

The device answers on I²C address `0b000001AA` where `AA` is set by the address jumper. So in the default configuration the address is `0x8`.

Any reads on the device will always return the same status byte with the following meaning:

```
0b00000000 - Everything alright (center LED is green)
0b00000010 - No supply on bus bar (center LED is orange)
0b00010000 - Fuse 1 open (center LED red, first fuse LED red)
0b00100000 - Fuse 2 open (center LED red, second fuse LED red)
0b01000000 - Fuse 3 open (center LED red, third fuse LED red)
0b10000000 - Fuse 4 open (center LED red, fourth fuse LED red)
```

If multiple fuses are open, multiple bits are set (just OR the values).

### Adapters

As the [Cerbo GX](https://www.victronenergy.de/communication-centres/cerbo-gx) doesn't provide any I²C interfaces, an adapter is needed. I chose the [C232HM-EDHSL-0](https://ftdichip.com/products/c232hm-edhsl-0/) from FTDI as it is available 'premade'. I personally used the 3.3V variant ([C232HM-DDHSL-0](https://ftdichip.com/products/c232hm-ddhsl-0/)) which provides less than the 5V required according to the manual, but it works on my device.

Any other FTDI adapter/board using an [FT232H](https://ftdichip.com/products/ft232hq/) chip should work. The bigger variants [FT2232H](https://ftdichip.com/products/ft2232hq/) and [FT4232H](https://ftdichip.com/products/ft4232hq/) won't work without adaptations in the software as they don't feature the open-drain option for the pins (see comment on page 4 of FTDI's [AN 255](https://www.ftdichip.com/Support/Documents/AppNotes/AN_255_USB%20to%20I2C%20Example%20using%20the%20FT232H%20and%20FT201X%20devices.pdf)). Be aware of counterfeit FTDI chips and buy from a trustworthy source!

The following connections need to be made:

![Schematic](doc/schematic.png)

As Venus OS supports those FTDI chips by default, it would use the Linux kernel's USB serial driver for them and scan the serial ports using `serial-starter`. To avoid this, I changed the VID/PID of the FT232H chip using FTDI's [FT_PROG](https://ftdichip.com/utilities/).

![Screenshot of FT_PROG](doc/vid_pid.png)

The VID 0x0403 / PID 0xD4F8 I used is out of a PID block I got from FTDI in 2005. Feel free to re-use it on your adapter/board as well.

Besides the VID/PID, I changed the Manufacturer to 'twam.info', the Product Description to 'I2C Master', Port A's Hardware to 245 FIFO and Port A's Driver to D2XX Direct. All those should be optional.

#### FTDI's C232HM-DxDHSL-0

See above.

#### Adafruit FT232H Breakout

Adafruit offers an [FT232H Breakout](https://www.adafruit.com/product/2264), which also works fine. I used the 3.3V supply (and not the 5V) as with the 5V the Lynx Distributors didn't answer I²C requests. The breakout always pulls SCL/SDA up to only 3.3V, which might not be enough for the Lynx Distributor if running at 5V.

## Software

To be able to use I²C with the FT232H chip its MPSSE mode must be used. Options like FTDI's official drivers or libftdi require native drivers to be compiled/installed on Venus OS, which are not available there.

Therefore the plugin uses [pyftdi](https://github.com/eblot/pyftdi), a pure Python implementation of the FTDI MPSSE protocol on top of [pyusb](https://github.com/pyusb/pyusb). Both are installed via `pip` by `install.sh`.

### Installation

Download into `/data/dbus-lynx-distributor` on your Venus device (e.g. Cerbo GX) and run `install.sh`.

If you clone the git repository, don't forget to also clone the submodules. Either by a recursive clone (`git clone --recursive …`) or an explicit submodule update (`git submodule update --init`).

`install.sh`

- installs `pip` (via `opkg`) and the Python modules `pyusb` and `pyftdi` (via `pip`) if they are missing,
- registers the service with Venus OS' service manager (daemontools) and
- adds itself to `/data/rc.local`.

As firmware updates replace the root file system, they remove `pip` and the Python modules again. Thanks to the entry in `/data/rc.local`, `install.sh` runs on every boot and reinstalls them. This requires an internet connection during boot. Until the modules are available, the service retries every 60 s.

If installing the Python modules fails due to missing Python standard modules (e.g. on older Venus OS versions), install the `python3-modules` package by `mount -o remount,rw / && opkg install python3-modules && mount -o remount,ro /`.

To restart the service run `restart.sh`. **Note:** after a restart of the service (also by `restart.sh` or `svc -t`), the Lynx Distributors may no longer answer on the I²C bus until the GX device is rebooted, so prefer rebooting the GX device. To remove the service run `uninstall.sh`, which stops the service and removes the `/data/rc.local` entry. The files in `/data/dbus-lynx-distributor` are kept.

Logs are written to `/var/log/dbus-lynx-distributor/current`. To view them with readable timestamps run `tai64nlocal < /var/log/dbus-lynx-distributor/current`.

### Configuration

Copy `config.sample.ini` to `config.ini` and adjust it to your needs. Each adapter is configured in a `[ftdi:<serial number>]` section, where `<serial number>` is the serial number of the USB adapter. It is logged when the device is found.

The `vid` and `pid` options in the `[general]` section set the USB vendor ID and product ID of the adapters to scan for. They default to `0x0403` and `0xD4F8`.

The I²C bus clock is set per adapter with `i2c_frequency` (in Hz, default 100 kHz). A lower clock can help if the log shows distributors that acknowledge their address but return no status, or answers from distributors that don't exist.

If no adapter is connected, the service keeps running and rescans every 10 seconds. If the USB communication with an adapter fails (e.g. because it was unplugged), the service restarts and waits for it to reappear. Other errors while polling are logged and polling continues, as a restart can leave the distributors unresponsive (see above). A distributor that doesn't answer, or acknowledges its address but returns no status, keeps its last state until it missed `connection_lost_polls` polls in a row (default 3, polled every 2 s). Only then it is reported as "connection lost", so single glitches on the I²C bus don't raise an alarm.