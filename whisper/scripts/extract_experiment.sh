#! /bin/bash
# this file should be run from the project root

mv ~/Downloads/whisper_experiments.zip whisper/zip_files.ignr

unzip whisper/zip_files.ignr/whisper_experiments.zip -d whisper/zip_files.ignr

mv whisper/zip_files.ignr/whisper_experiments/runs/* whisper/whisper_experiments/runs

rm -rf whisper/zip_files.ignr/*