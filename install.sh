#!/bin/bash
SCRIPT_DIR=$( cd -- "$( dirname -- "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )
SERVICE_NAME=$(basename "$SCRIPT_DIR")

# Venus OS runs everything as root, so pip's root warning is just noise
export PIP_ROOT_USER_ACTION=ignore

# set permissions for script files
chmod 744 "$SCRIPT_DIR/install.sh"
chmod 744 "$SCRIPT_DIR/restart.sh"
chmod 744 "$SCRIPT_DIR/uninstall.sh"
chmod 755 "$SCRIPT_DIR/service/run"
chmod 755 "$SCRIPT_DIR/service/log/run"

# The root filesystem is read-only on Venus OS and gets replaced on firmware
# updates. Only remount it read-write when something actually needs to be
# installed, and always switch it back to read-only afterwards.
ROOTFS_RW=0
make_rootfs_rw() {
    if [ $ROOTFS_RW -eq 0 ]
    then
        mount -o remount,rw /
        ROOTFS_RW=1
    fi
}
trap '[ $ROOTFS_RW -eq 1 ] && mount -o remount,ro /' EXIT

# install pip (not part of Venus OS by default)
if ! command -v pip3 > /dev/null 2>&1
then
    echo "pip3 not found, installing python3-pip ..."
    make_rootfs_rw
    opkg update && opkg install python3-pip
fi

# install missing python dependencies
install_python_module() {
    local module=$1
    local package=$2
    if ! python3 -c "import $module" > /dev/null 2>&1
    then
        echo "Python module '$module' not found, installing '$package' ..."
        make_rootfs_rw
        pip3 install "$package"
    fi
}
install_python_module usb pyusb
install_python_module pyftdi pyftdi

# create sym-link to run script in daemon
if [ ! -L "/service/$SERVICE_NAME" ]
then
    ln -s "$SCRIPT_DIR/service" "/service/$SERVICE_NAME"
fi

# add install-script to rc.local to be ready for firmware update
filename=/data/rc.local
if [ ! -f $filename ]
then
    touch $filename
    chmod 755 $filename
    echo "#!/bin/bash" >> $filename
    echo >> $filename
fi

# if not already added, then add to rc.local
grep -qxF "bash $SCRIPT_DIR/install.sh" $filename || echo "bash $SCRIPT_DIR/install.sh" >> $filename
