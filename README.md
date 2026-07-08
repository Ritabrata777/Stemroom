# Stemroom

Stemroom is a web-based AI stem splitter for songs. Upload an audio track and it separates the mix into clean, downloadable stems for:

- vocals
- drums
- bass
- guitar
- piano
- other

Live app: <https://stemroom.vercel.app>

Stemroom uses the open-source Demucs separation models behind a simple browser UI, then returns individual WAV files and a ZIP download for the full stem pack.

## Features

- Upload common audio formats, including MP3, WAV, FLAC, M4A, OGG, OPUS, AAC, AIFF, and WMA.
- Split tracks into six musical stems: vocals, drums, bass, guitar, piano, and other.
- Preview each separated stem in the browser.
- Download stems one by one or as a single ZIP archive.
- Detect very quiet stems and label them as `No source detected`.
- Run locally for larger files, or use the hosted Vercel version for quick uploads.

## How It Works

Stemroom has two runtime modes:

- **Local mode:** runs a hybrid Demucs pipeline. It uses `htdemucs` for stronger vocals, drums, and bass separation, then `htdemucs_6s` for guitar, piano, and other stems.
- **Hosted mode:** runs `htdemucs_6s` on Vercel so all six stems can finish inside the serverless time limit.

Acoustic, electric, rhythm, and lead guitar are returned together as one `guitar` stem. The current Demucs model does not split guitar styles into separate files.

## Tech Stack

- FastAPI backend
- Static HTML, CSS, and JavaScript frontend
- Demucs 4
- PyTorch CPU runtime
- FFmpeg and FFprobe
- Vercel Functions
- Vercel Blob for hosted uploads and stem downloads

## Project Structure

```text
.
|-- api/
|   |-- health.js          # hosted health check
|   |-- process.py         # hosted Vercel separation endpoint
|   |-- requirements.txt   # Python dependencies for Vercel
|   `-- upload.js          # Vercel Blob client upload handler
|-- bin/linux/             # bundled FFmpeg tools for Vercel
|-- model-cache/           # bundled Demucs model weights
|-- static/
|   |-- app.js             # browser upload and playback flow
|   |-- index.html         # app shell
|   `-- styles.css         # responsive interface styles
|-- app.py                 # local FastAPI app and separation engine
|-- demucs_worker.py       # Demucs subprocess wrapper
|-- requirements.txt       # local Python dependencies
`-- vercel.json            # Vercel deployment config
```

## Local Setup

### 1. Install FFmpeg

On Windows:

```powershell
winget install --id Gyan.FFmpeg
```

Open a new PowerShell window after installing FFmpeg so the updated PATH is available.

### 2. Create a Python environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 3. Run the app

```powershell
python -m uvicorn app:app --reload
```

Open <http://127.0.0.1:8000>.

## Hosted Deployment

The current production app is deployed on Vercel:

<https://stemroom.vercel.app>

Hosted processing uses Vercel Blob for direct browser uploads. The frontend uploads the song to Blob first, then the Python Vercel Function downloads it, separates it, uploads the finished stems, and deletes the temporary source file.

Required Vercel environment variable:

```text
BLOB_READ_WRITE_TOKEN
```

The deployed function is configured in `vercel.json` with a 300 second maximum duration.

## Limits

- Hosted uploads are limited to 100 MB.
- Local uploads are limited to 500 MB.
- Hosted processing must finish within Vercel's function timeout.
- CPU separation can take a few minutes for full songs.
- Stems are generated as WAV files, so downloads can be larger than the original upload.

For long tracks, local mode is more reliable than the hosted serverless mode.

## Troubleshooting

### `FFmpeg is missing`

Install FFmpeg, then restart the terminal and server.

### `Unexpected token ... is not valid JSON`

This usually means the hosted function returned a platform error, often because the job timed out before it could return JSON. Try a shorter track or run the app locally.

### A stem says `No source detected`

That stem was created, but the detected audio level was extremely quiet. This can happen when the original song has little or no content for that instrument.

### Vocals or drums sound imperfect

AI source separation is approximate. Dense mixes, heavy effects, live recordings, and compressed audio can leave artifacts.

## Notes

- Uploaded tracks and generated files are stored under `runtime/` in local mode.
- Completed local jobs are removed from the in-memory job list after 24 hours.
- The hosted app keeps final stem downloads in Vercel Blob.
- The bundled Linux FFmpeg binaries and Demucs model cache are included so Vercel can run without downloading them during every deployment.

## License

No license has been published yet.
