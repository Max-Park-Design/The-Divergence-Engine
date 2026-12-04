# The Divergence Engine

An interactive research printer by Max Park and Jude Pullen. The rotary dials shape where it looks, what it looks for and how far the image departs from the text. Turn the crank for a receipt and scan its QR code to follow the sources or ask a question.

The main build uses a **Jetson Orin Nano Super** and runs Granite on-device for USB PDFs. A [Raspberry Pi 4B or Pi 5](docs/setup-pi.md) can run the optional web-assisted edition.

## DIP switches

Bits are listed in physical switch order, 1 to 4. Start with `0000`.

| Bits | Receipt |
| --- | --- |
| `0000` | Text and image |
| `1000` | On-device AI with internet search and downloads |
| `0100` | Two images and three clues |
| `0010` | Image, recording link and three clues |
| `0110` | Country-linked book, film or public-domain poem |
| `0001` | Source-led Oblique Strategies card |

Switches 1 and 4 can combine with the media formats. Full USB input takes priority over web media.

## Build the Jetson edition

You'll need a Jetson with JetPack 6 and Python 3.10 or later, an Arduino Nano Every, a serial thermal printer, and Mistral and Brave Search API keys.

### 1. Upload the Arduino firmware

In Arduino IDE, install **Arduino megaAVR Boards** and select **Arduino Nano Every**. In Library Manager, install **Adafruit NeoPixel**, **Adafruit SSD1306**, **Adafruit GFX Library** and **Adafruit ADS1X15**. Open [the sketch](firmware/Unblocker/Unblocker.ino), select the Arduino's USB port and upload. Close Serial Monitor, then connect the Arduino and printer to the Jetson. See the [hardware guide](docs/hardware.md) for port and connection checks.

### 2. Install the Python controller

On the Jetson, run:

```bash
sudo apt install git python3-venv
git clone https://github.com/Max-Park-Design/The-Divergence-Engine.git
cd The-Divergence-Engine
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-jetson.txt
sudo usermod -aG dialout "$USER"
```

Sign out and back in for the serial permissions to take effect. Return to the project folder and reactivate `.venv`. Put your keys in `MISTRAL_API_KEY.txt` and `BRAVE_SEARCH_API_KEY.txt` beside `diveng.py`, one key per file. Git ignores both files.

### 3. Set up Ollama and Open Notebook

Install [Ollama for Linux](https://docs.ollama.com/linux). In the project folder, run:

```bash
ollama pull granite3.3:2b
ollama pull granite-embedding:30m
ollama create granite-engine -f Modelfile
cp .env.jetson.example .env
set -a
source .env
set +a
```

The example uses the Jetson's local Ollama server. If yours runs at a different address, set `UNBLOCKER_OLLAMA_API` in `.env` before loading it. Start [Open Notebook](https://www.open-notebook.ai/get-started.html) on the Jetson and create one notebook. The controller expects its API at `http://localhost:5055`.

### 4. Make the first receipt

```bash
python scripts/check_setup.py --build jetson
python diveng.py
```

Turn the USB sliders down and crank once. Check the print and scan the QR code from a device on the same network. Then test each USB slot with a PDF that contains selectable text. If the slots register in the wrong order, check `USB_PORT_MAP` in `diveng.py` against your hub.

### 5. Start on boot

After the manual test, stop the script with **Ctrl+C**. Copy [`deploy/diveng.service`](deploy/diveng.service) to `/etc/systemd/system/` and edit the copy to match your username and project path.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now diveng.service
journalctl -u diveng.service -f
```

[Jetson setup guide](docs/setup-jetson.md) · [Pi setup guide](docs/setup-pi.md) · [Software overview](docs/architecture.md)
