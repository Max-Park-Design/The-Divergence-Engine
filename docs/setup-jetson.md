# Jetson setup

Use a Jetson Orin Nano Super with JetPack 6 and Python 3.10 or later. Start with the [hardware and Arduino upload](hardware.md).

## 1. Install the controller

```bash
sudo apt install git python3-venv
git clone https://github.com/Max-Park-Design/The-Divergence-Engine.git
cd The-Divergence-Engine
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-jetson.txt
sudo usermod -aG dialout "$USER"
```

Sign out and back in after adding the serial permissions. Return to the project folder and reactivate `.venv`. Create `MISTRAL_API_KEY.txt` and `BRAVE_SEARCH_API_KEY.txt` beside `diveng.py`, with one key per file. Git ignores both.

## 2. Set up Ollama and Open Notebook

Install [Ollama for Linux](https://docs.ollama.com/linux), then run:

```bash
ollama pull granite3.3:2b
ollama pull granite-embedding:30m
ollama create granite-engine -f Modelfile
cp .env.jetson.example .env
set -a
source .env
set +a
```

The example points the controller at Ollama on the Jetson itself. Set `UNBLOCKER_OLLAMA_API` in `.env` if your Ollama endpoint is different.

For the standard hybrid mode, start [Open Notebook](https://www.open-notebook.ai/get-started.html) and create one notebook. The controller expects its API at `http://localhost:5055`.

## 3. Test the hardware

```bash
python scripts/check_setup.py --build jetson
python diveng.py
```

Start with the DIP switches off and USB sliders down. Crank once, check the print, and scan the QR from a device on the same network. Then test one readable PDF per USB slot. If a USB registers in the wrong slot, check `USB_PORT_MAP` against the new hub.

## 4. Start on boot

After the manual test, copy [`deploy/diveng.service`](../deploy/diveng.service) to `/etc/systemd/system/`, then replace `YOUR_USER` and the project path with your own.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now diveng.service
journalctl -u diveng.service -f
```
