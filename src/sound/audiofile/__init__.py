"""Reading single audio files: RIFF/WAVE parsing and decoding backends."""

from ._audioreader import AudioFile as AudioFile
from ._audioreader import UnreadableAudioError as UnreadableAudioError
from ._metadata import AudioMetadata as AudioMetadata
