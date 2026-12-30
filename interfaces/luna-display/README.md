# Luna display

A small touch screen for your desk that shows your day, tasks, focus timer, Luna's answers and pages from your plugins. It gets everything from the Luna iPhone app over Bluetooth, so it needs no Wi-Fi, server address or password in its code.

## What you need

- An **ESP32-2432S028** board, the 2.8 inch 320 x 240 touch screen often sold as the "Cheap Yellow Display"
- A USB cable that carries data
- An iPhone with the Luna app, connected to your Luna server

## Put the code on it

1. Install [PlatformIO](https://platformio.org/install/cli) (`pip install platformio`), or its VS Code extension.
2. Plug the board into your computer.
3. From this folder, run:

   ```bash
   cd firmware
   pio run -e cyd -t upload
   ```

   This replaces whatever is on the board. The first build downloads its tools and takes a few minutes.

If the colors or the picture look wrong, you have the newer version of the board: use `-e cyd_st7789` instead.
If no port is found, install the USB driver for the board's chip (usually CH340), or name the port with `--upload-port`.

## Connect it

1. In the Luna iPhone app, open **Apps**, then **Displays**, and tap **Connect**.
2. Type the code shown on the display when the iPhone asks.

From then on it connects by itself. The same page chooses its pages, their order, color, brightness and alerts. Any Luna plugin with a [card](../../server/plugins/README.md#cards) can be a page too.

## Changing the code

- `firmware/src/ui.cpp` is the interface, and `firmware/src/main.cpp` is the screen, touch and Bluetooth.
- The phone sends short JSON messages (`today`, `tasks`, `job`, `focus`, `away`, `luna`, `alert`, `card`, `layout`). `ui_handle` in `ui.cpp` lists what each one holds.
- For another ESP32 screen, set its driver and pins in `platformio.ini` and the touch pins in `main.cpp`. The interface is drawn for 320 x 240.
- The iPhone side is in `interfaces/mobile/ios/App/App/Displays`.
