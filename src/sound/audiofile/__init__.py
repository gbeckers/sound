"""Reading single audio files: RIFF/WAVE parsing and decoding backends."""

from ._audioreader import AudioFile as AudioFile
from ._audioreader import UnreadableAudioError as UnreadableAudioError
from ._metadata import AudioMetadata as AudioMetadata
from ._pipeline import get_read_threads as get_read_threads
from ._pipeline import set_read_threads as set_read_threads
