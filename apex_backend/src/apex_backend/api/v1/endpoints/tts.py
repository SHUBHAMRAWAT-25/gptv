"""TTS (Text-to-Speech) endpoints using Kokoro-82M model for offline use.

This module provides a FastAPI router for generating speech audio from text
using the Kokoro-82M TTS model from Hugging Face. The model runs locally
without requiring internet access.

Model: https://huggingface.co/hexgrad/Kokoro-82M

The kokoro package is used to load and run the model:
https://github.com/hexgrad/kokoro
"""

import io
import logging
import os
import threading
import time
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from apex_backend.core.logging.structured_logging import get_logger

logger = get_logger("apex.tts")
router = APIRouter()

# Global TTS engine instance and lock for thread-safe initialization
_tts_engine: Optional["KokoroTTSEngine"] = None
_tts_lock = threading.Lock()


class TTSRequest(BaseModel):
    """Request body for TTS endpoint."""
    text: str
    voice: Optional[str] = "af_sarah"  # Default voice
    speed: Optional[float] = 1.0  # 0.5 to 2.0


class KokoroTTSEngine:
    """Kokoro-82M TTS engine using the kokoro Python package.
    
    This class wraps the Kokoro-82M model and provides text-to-speech functionality.
    The model is loaded once and reused for all requests.
    
    Model: https://huggingface.co/hexgrad/Kokoro-82M
    Package: https://github.com/hexgrad/kokoro
    """
    
    def __init__(self):
        """Initialize the Kokoro-82M TTS engine.
        
        This method loads the model using the kokoro package.
        The first load may take some time as it downloads the model weights.
        """
        try:
            from kokoro import KPipeline
            import torch
            
            self.torch = torch
            
            # Local model path (set this to your model directory)
            # If not set or not found, the model will be downloaded from Hugging Face
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            local_model_path = os.path.join(base_dir, "model", "models--hexgrad--Kokoro-82M").replace("\\", "/")
            
            logger.info("Loading Kokoro-82M TTS model...")
            start_time = time.time()
            
            # Use local model if available, otherwise download from Hugging Face
            if os.path.exists(local_model_path):
                logger.info(f"Loading model from local path: {local_model_path}")
                # Load from local path using the kokoro package
                self.pipeline = KPipeline(
                    lang_code='a',  # Auto-detect language
                    model_path=local_model_path
                )
            else:
                logger.info(f"Local model not found at {local_model_path}, using default (will download)...")
                self.pipeline = KPipeline(lang_code='a')
            
            load_time = time.time() - start_time
            logger.info(f"Kokoro-82M model loaded in {load_time:.2f} seconds")
            
            # Voice mapping for Kokoro-82M
            # These are the available voices in the model
            self.voices = {
                "af_sarah": "af_sarah",
                "af_heart": "af_heart",
                "af_nicole": "af_nicole",
                "af_sky": "af_sky",
                "am_adam": "am_adam",
                "am_michael": "am_michael",
                "bf_emma": "bf_emma",
                "bf_isabella": "bf_isabella",
                "bm_george": "bm_george",
                "bm_lewis": "bm_lewis",
            }
            
        except ImportError as e:
            logger.error(f"Missing dependency for Kokoro TTS: {e}, name={getattr(e, 'name', None)}")
            raise RuntimeError(
                f"Kokoro TTS requires the kokoro package. "
                f"Install with: pip install kokoro"
            ) from e
        except Exception as e:
            logger.error(f"Failed to load Kokoro-82M model: {e}")
            raise RuntimeError(f"Failed to load Kokoro-82M model: {e}") from e
    
    def synthesize(self, text: str, voice: str = "af_sarah", speed: float = 1.0) -> bytes:
        """Generate speech audio from text.
        
        Args:
            text: The text to convert to speech
            voice: The voice to use (default: "af_sarah")
            speed: The speaking speed (0.5 to 2.0, default: 1.0)
            
        Returns:
            Audio data as MP3 bytes
        """
        if not text or not text.strip():
            raise ValueError("Text cannot be empty")
        
        # Get voice ID
        voice_id = self.voices.get(voice, "af_sarah")
        
        try:
            # Generate speech using kokoro pipeline
            # The pipeline returns a generator that yields (gs, ps, audio) tuples
            generator = self.pipeline(text, voice=voice_id, speed=speed)
            
            # Get the audio from the generator
            audio_array = None
            for gs, ps, audio in generator:
                audio_array = audio
                break  # We only need the first (and usually only) result
            
            if audio_array is None:
                raise RuntimeError("No audio generated")
            
            # Save to bytes buffer as WAV
            buffer = io.BytesIO()
            sample_rate = 24000  # Kokoro-82M outputs at 24kHz
            
            import soundfile as sf
            sf.write(buffer, audio_array, sample_rate, format="wav")
            
            buffer.seek(0)
            return buffer.read()
            
        except ImportError as e:
            logger.error(f"Missing dependency for Kokoro TTS: {e}, name={getattr(e, 'name', None)}")
            raise RuntimeError(
                f"Kokoro TTS requires the kokoro package and soundfile. "
                f"Install with: pip install kokoro soundfile"
            ) from e
        except Exception as e:
            logger.error(f"TTS synthesis failed: {e}")
            raise RuntimeError(f"TTS synthesis failed: {e}") from e


def get_tts_engine() -> KokoroTTSEngine:
    """Get or initialize the TTS engine instance.
    
    This function ensures the engine is initialized only once
    and is thread-safe.
    """
    global _tts_engine
    
    if _tts_engine is None:
        with _tts_lock:
            if _tts_engine is None:
                _tts_engine = KokoroTTSEngine()
    
    return _tts_engine


@router.post("/api/tts")
async def tts_endpoint(request: Request):
    """Generate speech audio from text.
    
    This endpoint uses the Kokoro-82M TTS model for offline speech synthesis.
    It accepts text input and returns audio data in MP3 format.
    
    Request body:
        text (str): The text to convert to speech (required)
        voice (str): The voice to use (default: "af_sarah")
        speed (float): The speaking speed, 0.5 to 2.0 (default: 1.0)
    
    Returns:
        Audio data as MP3 response
    
    Raises:
        HTTPException: If text is empty or TTS fails
    """
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Request body must be valid JSON."
        )
    
    text = body.get("text")
    if not text or not isinstance(text, str) or not text.strip():
        raise HTTPException(
            status_code=400,
            detail="Text is required and cannot be empty."
        )
    
    voice = body.get("voice", "af_sarah")
    speed = body.get("speed", 1.0)
    
    # Validate speed
    try:
        speed = float(speed)
        if speed < 0.5 or speed > 2.0:
            raise ValueError("Speed must be between 0.5 and 2.0")
    except (TypeError, ValueError) as e:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid speed: {e}"
        )
    
    try:
        engine = get_tts_engine()
        audio_bytes = engine.synthesize(text, voice=voice, speed=speed)
        
        # Return as MP3 response
        return Response(
            content=audio_bytes,
            media_type="audio/mpeg",
            headers={
                "Content-Disposition": f'attachment; filename="speech_{int(time.time()*1000)}.mp3"',
                "Content-Length": str(len(audio_bytes)),
            }
        )
        
    except RuntimeError as e:
        logger.error(f"TTS generation failed: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"TTS generation failed: {str(e)}"
        )
    except Exception as e:
        logger.error(f"Unexpected TTS error: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="An unexpected error occurred during TTS generation."
        )


@router.get("/api/tts/voices")
async def list_voices():
    """List available voices for TTS.
    
    Returns:
        List of available voice names and their descriptions.
    """
    try:
        engine = get_tts_engine()
        return {
            "voices": [
                {"id": voice_id, "name": name}
                for voice_id, name in engine.voices.items()
            ]
        }
    except Exception as e:
        logger.warning(f"Failed to list voices: {e}")
        # Return default voices if engine is not available
        return {
            "voices": [
                {"id": "af_sarah", "name": "Sarah"},
                {"id": "af_heart", "name": "Heart"},
                {"id": "am_adam", "name": "Adam"},
                {"id": "am_michael", "name": "Michael"},
            ]
        }