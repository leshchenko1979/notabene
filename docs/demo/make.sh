#!/bin/sh
# Rebuild docs/demo.mp4 from the assets in this directory.
#
#   sh make.sh          # writes ../demo.mp4  (docs/demo.mp4, relative to this file)
#
# Needs python3 with Pillow (panels/captions/cold), ffmpeg, and the two
# DejaVu fonts under /usr/share/fonts/truetype/dejavu/. Everything else —
# the recording, the microphone clip, the click samples — is in assets/.
#
# Order matters: panels.py and cold.py write the stills and cold_times.txt,
# captions.py writes the caption bands, build.py assembles and muxes.
set -eu
cd "$(dirname "$0")"
rm -rf work && mkdir work && cd work
python3 ../panels.py
python3 ../cold.py
python3 ../captions.py
python3 ../build.py
cp demo.mp4 ../../demo.mp4
echo "wrote $(cd ../.. && pwd)/demo.mp4"
