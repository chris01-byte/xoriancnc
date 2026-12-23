export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 QT_QPA_PLATFORM=wayland QTWEBENGINE_DISABLE_SANDBOX=1 XORIAN_TEST=1 QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu"
mkdir -p -m 700 /tmp/xdg
timeout 24 cage -- sh -c "python3 /home/pruefer/proto/kiosk.py & sleep 13; grim /home/pruefer/kiosk/kiosk.png; kill %1"
