"""Constants for Alexa Home Media."""

DOMAIN = "alexa_home_media"
NAME = "Alexa Home Media"
VERSION = "0.1.2"

CONF_ENTITIES = "entities"
CONF_MEDIA_FOLDER = "media_folder"
CONF_EXTERNAL_BASE_URL = "external_base_url"
CONF_ROOM_NAMES = "room_names"
CONF_SECRET = "secret"

DEFAULT_MEDIA_FOLDER = "/media"

SERVICE_PLAY_BY_NAME = "play_by_name"
SERVICE_PLAY_URL = "play_url"
SERVICE_ANNOUNCE = "announce"
SERVICE_VOICE_COMMAND = "voice_command"
SERVICE_RESOLVE_BY_NAME = "resolve_by_name"
SERVICE_REFRESH_INDEX = "refresh_index"

ALEXA_PLATFORMS = {"alexa_media", "alexa_devices"}
SIGNAL_INDEX_UPDATED = f"{DOMAIN}_index_updated"

STREAM_PATH = "/api/alexa_home_media/stream"
# Signed URLs handed to Amazon must live long enough for a queue to finish,
# but not forever. Six hours is the ceiling we mint.
STREAM_TOKEN_TTL = 6 * 60 * 60
SSML_TOKEN_TTL = 60 * 60

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".ogg", ".wav", ".flac"}
PLAYLIST_EXTENSIONS = {".m3u", ".m3u8"}

# Amazon SSML <audio> hard limits (fetched by Amazon's servers, not the Echo).
SSML_MAX_SECONDS = 240
SSML_SAMPLE_RATES = {16000, 22050, 24000}
SSML_MAX_BITRATE = 64000  # spec is 48 kbps; allow a little encoder headroom
