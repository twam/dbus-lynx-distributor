#!/bin/bash
SCRIPT_DIR=$( cd -- "$( dirname -- "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )
SERVICE_NAME=$(basename "$SCRIPT_DIR")

# remove only the line added by install.sh from rc.local
filename=/data/rc.local
if [ -f $filename ]
then
    grep -vxF "bash $SCRIPT_DIR/install.sh" $filename > $filename.tmp
    # write back via cat to keep the file's permissions
    cat $filename.tmp > $filename
    rm $filename.tmp
fi

# Remove the service from svscan first, so it doesn't get started again, then
# stop the service and its logger and let their supervise processes exit.
if [ -L "/service/$SERVICE_NAME" ]
then
    rm "/service/$SERVICE_NAME"
fi
svc -dx "$SCRIPT_DIR/service" "$SCRIPT_DIR/service/log" 2> /dev/null
