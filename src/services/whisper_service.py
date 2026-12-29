import asyncio
import io
from math import gcd
from pathlib import Path
import numpy as np
import soundfile as sf
import torch
from fastapi import UploadFile
from peft import PeftModel
from scipy.signal import resample_poly
from transformers import WhisperForConditionalGeneration,WhisperProcessor
from .base_service import Base


class WhisperService(Base):

    SUPPORTED_EXTENSIONS = {".wav", ".flac", ".ogg", ".mp3"}
    SAMPLE_RATE = 16000

    def __init__(self):
        super().__init__()
        self.device="cuda" if torch.cuda.is_available() else "cpu"
        self.dtype=torch.float16 if self.device=="cuda" else torch.float32
        self.processor,self.model=self.load_model()

    def load_model(self)->tuple[WhisperProcessor,WhisperForConditionalGeneration]:
        self.logger.info(f"Loading whisper model {self.settings.WHISPER_BASE_MODEL_NAME} "
                         f"with adapter {self.settings.WHISPER_ADAPTER_PATH} on {self.device}")
        try:
            processor_path=self.settings.WHISPER_ADAPTER_PATH or self.settings.WHISPER_BASE_MODEL_NAME
            processor=WhisperProcessor.from_pretrained(processor_path)

            model=WhisperForConditionalGeneration.from_pretrained(self.settings.WHISPER_BASE_MODEL_NAME,
                                                                  dtype=torch.float32)
            if self.settings.WHISPER_ADAPTER_PATH:
                model=PeftModel.from_pretrained(model,self.settings.WHISPER_ADAPTER_PATH)
                model=model.merge_and_unload()

            model.generation_config.language=self.settings.WHISPER_LANGUAGE
            model.generation_config.task=self.settings.WHISPER_TASK
            model.generation_config.forced_decoder_ids=None
            model=model.to(self.device,dtype=self.dtype).eval()

            self.logger.info("Whisper model loaded")
            return processor,model

        except Exception:
            self.logger.error("Failed to load the whisper model",exc_info=True)
            raise

    def load_audio_16k(self,data:bytes)->np.ndarray:
        try:
            audio,sr=sf.read(io.BytesIO(data))
        except sf.SoundFileError as error:
            raise ValueError(f"Could not read the audio file: {error}") from error

        if audio.size == 0:
            raise ValueError("Audio file has no samples")

        if audio.ndim == 2:
            audio=audio.mean(axis=1)

        if sr != self.SAMPLE_RATE:
            common=gcd(sr,self.SAMPLE_RATE)
            audio=resample_poly(audio,self.SAMPLE_RATE // common,sr // common)

        return audio.astype("float32")

    def generate_text(self,audio:np.ndarray)->str:
        input_features=self.processor.feature_extractor(audio,sampling_rate=self.SAMPLE_RATE).input_features
        input_features=torch.tensor(np.array(input_features),dtype=self.dtype,device=self.device)

        with torch.inference_mode():
            predicted_ids=self.model.generate(input_features,
                                              language=self.settings.WHISPER_LANGUAGE,
                                              task=self.settings.WHISPER_TASK,
                                              num_beams=self.settings.WHISPER_NUM_BEAMS,
                                              max_length=self.settings.WHISPER_GENERATION_MAX_LENGTH)

        return self.processor.tokenizer.batch_decode(predicted_ids,skip_special_tokens=True)[0].strip()

    async def transcribe(self,audio:UploadFile)->str:
        filename=audio.filename or ""
        if len(filename) > 255:
            raise ValueError("File name is too long (maximum 255 characters)")
        extension=Path(filename).suffix.lower()
        self.logger.info(f"start transcribing a {extension} file")

        if extension not in self.SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"Unsupported audio type '{extension}'. "
                f"Supported types: {', '.join(sorted(self.SUPPORTED_EXTENSIONS))}"
            )

        data=await audio.read()

        if not data:
            raise ValueError("Audio file is empty")

        max_bytes=self.settings.WHISPER_MAX_FILE_SIZE_MB * 1024 * 1024
        if len(data) > max_bytes:
            raise ValueError(f"Audio file is larger than {self.settings.WHISPER_MAX_FILE_SIZE_MB} MB")

        samples=await asyncio.to_thread(self.load_audio_16k,data)

        try:
            text=await asyncio.to_thread(self.generate_text,samples)
        except Exception:
            self.logger.error("Unexpected error while transcribing audio",exc_info=True)
            raise

        if not text:
            raise ValueError("No speech was recognized in the audio")

        self.logger.info("finish transcribing audio")
        return text
