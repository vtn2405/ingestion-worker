import logging
import os
import asyncio
from typing import List, Dict, Any
from .base import TranscriptProvider
# from yt_dlp import YoutubeDL # Uncomment when implementing the real logic
import httpx

logger = logging.getLogger(__name__)

class AsrApiProvider(TranscriptProvider):
    def __init__(self):
        self.api_key = os.environ.get("DEEPGRAM_API_KEY") # or GROQ_API_KEY
        self.proxy_url = os.environ.get("RESIDENTIAL_PROXY_URL")

    async def fetch(self, video_id: str, language: str) -> List[Dict[str, Any]]:
        logger.info(f"Fetching from Provider C (ASR) for {video_id} - REAL FALLBACK")
        
        if not self.api_key:
            raise Exception("Provider C API Key not configured")

        temp_dir = "/tmp"
        output_template = f"{temp_dir}/{video_id}.%(ext)s"
        audio_file = None
        
        try:
            # PHASE 1: DOWNLOAD
            logger.info(f"[Phase 1] Downloading audio for {video_id} using yt-dlp")
            cmd = [
                "yt-dlp",
                "-f", "bestaudio[ext=m4a]/bestaudio",
                "--extract-audio",
                "--extractor-args", "youtube:player_client=android,web",
                "-o", output_template,
                f"https://www.youtube.com/watch?v={video_id}"
            ]
            if self.proxy_url:
                cmd.extend(["--proxy", self.proxy_url])
                
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await process.communicate()
            
            if process.returncode != 0:
                logger.error(f"yt-dlp error: {stderr.decode('utf-8', errors='ignore')}")
                raise Exception(f"Failed to download audio for {video_id}")
                
            import glob
            files = glob.glob(f"{temp_dir}/{video_id}.*")
            if not files:
                raise Exception("Audio file not found after download")
            audio_file = files[0]
            logger.info(f"[Phase 1] Downloaded audio to {audio_file}")
            
            # PHASE 2: TRANSCRIBE
            logger.info(f"[Phase 2] Transcribing {audio_file} via Deepgram API")
            # If language is en, use nova-2, otherwise let deepgram auto-detect or use the provided lang
            lang_param = f"&language={language}" if language else "&detect_language=true"
            dg_url = f"https://api.deepgram.com/v1/listen?model=nova-2&smart_format=true{lang_param}"
            
            headers = {
                "Authorization": f"Token {self.api_key}",
                "Content-Type": "application/octet-stream"
            }
            
            with open(audio_file, "rb") as f:
                audio_data = f.read()
                
            async with httpx.AsyncClient(timeout=180.0) as client:
                resp = await client.post(dg_url, headers=headers, content=audio_data)
                resp.raise_for_status()
                dg_result = resp.json()
                
            logger.info(f"[Phase 2] Deepgram transcription completed")
            
            # PHASE 3: NORMALIZE
            logger.info(f"[Phase 3] Normalizing transcript into 3-5s chunks")
            try:
                words = dg_result["results"]["channels"][0]["alternatives"][0]["words"]
            except KeyError:
                logger.error("Deepgram response missing expected fields")
                words = []
                
            segments = []
            if words:
                current_text = []
                current_start = words[0]["start"]
                
                for w in words:
                    current_text.append(w.get("punctuated_word") or w["word"])
                    # If window is >= 4 seconds, flush
                    if w["end"] - current_start >= 4.0:
                        segments.append({
                            "text": " ".join(current_text),
                            "start": current_start,
                            "duration": w["end"] - current_start
                        })
                        current_text = []
                        current_start = w["end"] # Next start
                        
                # Flush remaining
                if current_text:
                    end_time = words[-1]["end"]
                    segments.append({
                        "text": " ".join(current_text),
                        "start": current_start,
                        "duration": end_time - current_start
                    })
            
            logger.info(f"[Phase 3] Normalized into {len(segments)} segments")
            return segments
            
        except Exception as e:
            logger.error(f"Provider C failed: {e}")
            raise
        finally:
            # CLEANUP
            if audio_file and os.path.exists(audio_file):
                logger.info(f"[Cleanup] Removing temp file {audio_file}")
                try:
                    os.remove(audio_file)
                except Exception as e:
                    logger.error(f"Failed to remove {audio_file}: {e}")
