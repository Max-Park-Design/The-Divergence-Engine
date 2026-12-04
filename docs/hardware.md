# Hardware and firmware

## Upload the Arduino sketch

1. In Arduino IDE, install **Arduino megaAVR Boards** in Boards Manager and select **Arduino Nano Every**. [Arduino board setup](https://docs.arduino.cc/tutorials/nano-every/getting-started/)
2. In Library Manager, install **Adafruit NeoPixel**, **Adafruit SSD1306**, **Adafruit GFX Library** and **Adafruit ADS1X15**. Accept their dependencies.
3. Open [`firmware/Unblocker/Unblocker.ino`](../firmware/Unblocker/Unblocker.ino), select the USB port and upload.
4. Close Serial Monitor before running the controller. Connect the Arduino and printer to the Jetson and check the ports.

   ```bash
   ls /dev/ttyACM* /dev/ttyUSB*
   ```

The Arduino normally appears as `/dev/ttyACM0` and the printer as `/dev/ttyUSB0`. The Arduino serial rate is **115200 baud**.

## DIP wiring

Connect switches **1–4** to **D11, D10, D9 and D8**, respectively. Each closed switch connects its input to Arduino ground. The firmware uses internal pull-ups and reports the four bits in switch order. Turn the switches off for the first crank.

## Connection check

| Part | What to check |
| --- | --- |
| Rotary dials | Country selection, topic filter and distance between outputs. The three OLED animations live in `oled_graphics/`. |
| USB sliders | Five positions map to the physical USB hub. Confirm each position with a drive containing one readable PDF. |
| Arduino inputs and LEDs | Match the pin assignments in the [sketch](../firmware/Unblocker/Unblocker.ino). |
| Thermal printer | Verify a complete print and scan its QR from another device on the same network. |

Continue with [Jetson setup](setup-jetson.md).
