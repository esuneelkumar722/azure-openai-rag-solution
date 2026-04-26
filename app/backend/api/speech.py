"""
Text-to-speech endpoint using Azure Cognitive Services Speech REST API.

Why REST API instead of the Speech SDK:
  The Azure Speech SDK requires a subscription key for most authentication paths.
  The REST API accepts an Azure AD Bearer token (from DefaultAzureCredential /
  managed identity), which keeps our zero-secrets policy consistent.

Endpoint:
  POST /speech
  Body: {"text": "Hello world", "voice": "en-US-JennyNeural"}
  Response: audio/mpeg (MP3 bytes)

The frontend calls this after receiving a chat response to read it aloud.
Uses the Azure Neural TTS v1 REST endpoint with SSML markup.
"""

import logging
from xml.etree.ElementTree import Element, SubElement, tostring

import httpx
from azure.identity.aio import DefaultAzureCredential
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

router = APIRouter()
logger = logging.getLogger(__name__)

# Neural TTS voices that work well for enterprise applications.
# Full list: https://learn.microsoft.com/azure/ai-services/speech-service/language-support
_DEFAULT_VOICE = "en-US-JennyNeural"
_AUDIO_FORMAT = "audio-16khz-32kbitrate-mono-mp3"


class SpeechRequest(BaseModel):
    text: str
    voice: str = _DEFAULT_VOICE
    rate: str = "0%"    # speaking rate adjustment e.g. "-10%" or "+20%"
    pitch: str = "0%"   # pitch adjustment e.g. "-5%" or "+10%"


def _build_ssml(text: str, voice: str, rate: str, pitch: str) -> str:
    """
    Builds SSML (Speech Synthesis Markup Language) for the TTS request.
    SSML gives fine-grained control over voice, rate, and pitch.
    """
    speak = Element("speak", version="1.0")
    speak.set("xmlns", "http://www.w3.org/2001/10/synthesis")
    speak.set("xml:lang", "en-US")

    voice_elem = SubElement(speak, "voice", name=voice)
    prosody = SubElement(voice_elem, "prosody", rate=rate, pitch=pitch)
    prosody.text = text

    return '<?xml version="1.0"?>' + tostring(speak, encoding="unicode")


@router.post("/speech")
async def text_to_speech(request: Request, body: SpeechRequest) -> Response:
    """
    Converts text to MP3 audio using Azure Neural TTS.
    Disabled when USE_SPEECH_OUTPUT=false (returns 404).
    """
    settings = request.app.state.settings

    if not settings.use_speech_output:
        raise HTTPException(status_code=404, detail="Speech output is not enabled.")

    if not body.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty.")

    # Acquire Azure AD token — same managed identity used by all other Azure SDKs
    credential = DefaultAzureCredential()
    try:
        token = await credential.get_token("https://cognitiveservices.azure.com/.default")
    finally:
        await credential.close()

    region = settings.azure_speech_region
    url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    ssml = _build_ssml(body.text, body.voice, body.rate, body.pitch)

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            url,
            content=ssml.encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token.token}",
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": _AUDIO_FORMAT,
                "User-Agent": "azure-openai-rag-solution",
            },
        )

    if response.status_code != 200:
        logger.error("Speech API returned %d: %s", response.status_code, response.text[:200])
        raise HTTPException(
            status_code=502,
            detail=f"Azure Speech Service returned status {response.status_code}",
        )

    return Response(
        content=response.content,
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store"},
    )
