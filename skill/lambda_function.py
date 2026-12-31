"""Alexa skill backend for Alexa Home Media (AWS Lambda or any HTTPS host).

"Alexa, ask home media to play <title> [in the <room>]"

Flow: PlayIntent -> POST Home Assistant service
alexa_home_media.resolve_by_name (response) -> signed stream URL ->
AudioPlayer.Play directive (long media) or SSML <audio> (short MP3).
The Echo streams the file from Home Assistant over public HTTPS;
Amazon's servers never see a LAN address or an unsigned URL.

Environment (never hardcode):
  HA_BASE_URL  e.g. https://your-instance.ui.nabu.casa  (no trailing slash)
  HA_TOKEN     Home Assistant long-lived access token

Enable the AudioPlayer interface on the skill in the Alexa developer
console, and paste skill/interaction_model.json as the interaction model.
"""

from __future__ import annotations

import json
import os
import urllib.request
from xml.sax.saxutils import escape


def _ha_resolve(title: str, room: str | None) -> dict:
    base = os.environ["HA_BASE_URL"].rstrip("/")
    token = os.environ["HA_TOKEN"]
    payload = {"name": title}
    if room:
        payload["room"] = room
    request = urllib.request.Request(
        f"{base}/api/services/alexa_home_media/resolve_by_name?return_response=true",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - fixed HA URL
        body = json.loads(response.read().decode("utf-8"))
    # HA wraps service responses as {"service_response": {...}}.
    return body.get("service_response", body)


def _response(speech: str | None = None, directives: list | None = None,
              session_attributes: dict | None = None, end_session: bool = True) -> dict:
    response: dict = {"version": "1.0", "response": {"shouldEndSession": end_session}}
    if session_attributes is not None:
        response["sessionAttributes"] = session_attributes
    if speech:
        response["response"]["outputSpeech"] = {"type": "SSML", "ssml": f"<speak>{speech}</speak>"}
    if directives:
        response["response"]["directives"] = directives
    return response


def build_play_response(resolved: dict) -> dict:
    """AudioPlayer for long media, SSML <audio> for short eligible MP3s."""
    title = resolved.get("title", "your media")
    url = resolved["stream_url"]
    duration = resolved.get("duration") or 0
    if resolved.get("ssml_eligible") and duration <= 240:
        ssml = f'Playing {escape(title)}<audio src="{escape(url, {chr(34): "&quot;"})}"/>'
        return _response(speech=ssml)
    directive = {
        "type": "AudioPlayer.Play",
        "playBehavior": "REPLACE_ALL",
        "audioItem": {
            "stream": {
                "token": f"ahm:{title}",
                "url": url,
                "offsetInMilliseconds": 0,
            },
            "metadata": {
                "title": title,
                "subtitle": resolved.get("artist") or "Alexa Home Media",
            },
        },
    }
    attributes = {"last_title": title, "queue": resolved.get("queue", [])}
    return _response(
        speech=f"Playing {escape(title)}",
        directives=[directive],
        session_attributes=attributes,
    )


def _slot_value(intent: dict, name: str) -> str | None:
    slot = (intent.get("slots") or {}).get(name) or {}
    value = slot.get("value")
    return value.strip() if isinstance(value, str) and value.strip() else None


def lambda_handler(event: dict, context=None) -> dict:  # noqa: ARG001 - Lambda signature
    request = event.get("request", {})
    request_type = request.get("type")

    if request_type == "LaunchRequest":
        return _response(
            speech="Home Media. Say play, then a song or playlist from your library.",
            end_session=False,
        )

    if request_type == "AudioPlayer.PlaybackNearlyFinished":
        # Queue the next track Home Assistant resolved for us, if any.
        queue = (event.get("session") or {}).get("attributes", {}).get("queue") or []
        if queue:
            nxt = queue[0]
            directive = {
                "type": "AudioPlayer.Play",
                "playBehavior": "ENQUEUE",
                "audioItem": {
                    "stream": {
                        "token": f"ahm:{nxt.get('title', 'next')}",
                        "url": nxt["stream_url"],
                        "offsetInMilliseconds": 0,
                    },
                    "metadata": {"title": nxt.get("title", "")},
                },
            }
            return _response(directives=[directive])
        return _response()

    if request_type and request_type.startswith("AudioPlayer."):
        return _response()  # PlaybackStarted/Stopped/Failed: acknowledge

    if request_type == "IntentRequest":
        intent = request.get("intent", {})
        name = intent.get("name")
        if name == "PlayIntent":
            title = _slot_value(intent, "title")
            room = _slot_value(intent, "room")
            if not title:
                return _response(speech="What should I play?", end_session=False)
            try:
                resolved = _ha_resolve(title, room)
            except Exception:  # noqa: BLE001 - speak a useful failure, leak nothing
                return _response(
                    speech="I could not reach Home Assistant, or that title is not in your library."
                )
            return build_play_response(resolved)
        if name in {"AMAZON.PauseIntent", "AMAZON.StopIntent", "AMAZON.CancelIntent"}:
            return _response(directives=[{"type": "AudioPlayer.Stop"}])
        if name == "AMAZON.ResumeIntent":
            attributes = (event.get("session") or {}).get("attributes", {})
            last = attributes.get("last_title")
            if last:
                try:
                    return build_play_response(_ha_resolve(last, None))
                except Exception:  # noqa: BLE001
                    pass
            return _response(speech="Nothing to resume. Say play, then a title.", end_session=False)
        if name == "AMAZON.HelpIntent":
            return _response(
                speech="Say: ask home media to play a song or playlist from your Home Assistant library.",
                end_session=False,
            )
        return _response(speech="Sorry, I did not understand that.", end_session=False)

    return _response()
