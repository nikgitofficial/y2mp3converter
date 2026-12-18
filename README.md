# YouTube to MP3 (Django)

## Setup
1. Install ffmpeg and make sure it is on your PATH.
2. `python -m venv venv && source venv/bin/activate`  (Windows: `venv\Scripts\activate`)
3. `pip install -r requirements.txt`
4. `python manage.py runserver`
5. Open http://127.0.0.1:8000

Converted files are stored in `downloads/` and removed after one hour.
For production, set DJANGO_SECRET_KEY, DJANGO_DEBUG=0 and DJANGO_ALLOWED_HOSTS,
and run with gunicorn using a single process (job state is held in memory).

## Minus one (vocals removed)
Tick "Minus one" on the page.
- **Fast (ffmpeg)**: works out of the box. Removes centre-panned vocals; results vary by song
  and some backing vocals may remain.
- **Best quality (Demucs AI)**: much cleaner, but needs Demucs (large download, includes
  PyTorch) and is slow on CPU. PyTorch lags behind the newest Python, so create the venv with
  Python 3.12:

      py -3.12 -m venv venv312
      venv312\Scripts\activate
      pip install -r requirements.txt
      pip install "torch==2.8.*" "torchaudio==2.8.*" soundfile
      pip install demucs numpy
      python manage.py runserver

## File name and clip length
- **File name**: optional. Leave blank to use the video title. For playlists the name is
  numbered (name 01, name 02, ...).
- **Length**: full song, or a 20 / 30 second clip starting at the second you choose.
  The clip is cut before vocal removal, so AI minus-one on a short clip is much faster.
