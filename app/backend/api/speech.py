"""Text-to-speech via Azure Speech REST API with AAD auth (zero-secrets)."""

import logging
import time
from xml.etree.ElementTree import Element, SubElement, tostring

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

router = APIRouter()
logger = logging.getLogger(__name__)

_DEFAULT_VOICE = "en-US-JennyNeural"
_AUDIO_FORMAT = "audio-16khz-32kbitrate-mono-mp3"


class SpeechRequest(BaseModel):
    text: str
    voice: str = _DEFAULT_VOICE
    rate: str = "0%"    # speaking rate adjustment e.g. "-10%" or "+20%"
    pitch: str = "0%"   # pitch adjustment e.g. "-5%" or "+10%"


def _build_ssml(text: str, voice: str, rate: str, pitch: str) -> str:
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

    credential = request.app.state.credential
    client = request.app.state.http_client

    # AAD token cached at app level — AzureCliCredential on Windows spawns
    # az.cmd subprocess per call (~3-4s). Token valid ~1h, refreshed 5 min early.
    aad_cache = request.app.state.aad_token_cache
    now = time.monotonic()
    if not aad_cache["token"] or now >= aad_cache["expires_at"]:
        t0 = time.monotonic()
        raw = await credential.get_token("https://cognitiveservices.azure.com/.default")
        aad_cache["token"] = raw.token
        aad_cache["expires_at"] = now + max(raw.expires_on - time.time() - 300, 300)
        logger.debug("get_token (fresh): %.2fs", time.monotonic()-t0)
    else:
        logger.debug("get_token (cached)")

    region = settings.azure_speech_region
    tts_url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"

    speech_account_name = settings.azure_speech_resource_id.split("/")[-1]
    issue_token_url = f"https://{speech_account_name}.cognitiveservices.azure.com/sts/v1.0/issueToken"
    ssml = _build_ssml(body.text, body.voice, body.rate, body.pitch)

    token_cache = request.app.state.speech_token_cache
    now = time.monotonic()
    if not token_cache["token"] or now >= token_cache["expires_at"]:
        t1 = time.monotonic()
        token_resp = await client.post(issue_token_url, headers={"Authorization": f"Bearer {aad_cache['token']}"})
        logger.debug("issueToken: %.2fs", time.monotonic()-t1)
        if token_resp.status_code != 200:
            logger.error("Speech issueToken failed %d: %s", token_resp.status_code, token_resp.text[:300])
            raise HTTPException(status_code=502, detail=f"Failed to acquire Speech token (status {token_resp.status_code}).")
        token_cache["token"] = token_resp.text
        token_cache["expires_at"] = now + 540
    speech_token = token_cache["token"]

    t2 = time.monotonic()
    response = await client.post(
        tts_url,
        content=ssml.encode("utf-8"),
        headers={
            "Authorization": f"Bearer {speech_token}",
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": _AUDIO_FORMAT,
            "User-Agent": "azure-openai-rag-solution",
        },
    )
    logger.debug("TTS synthesis: %.2fs  text_len=%d", time.monotonic()-t2, len(body.text))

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
