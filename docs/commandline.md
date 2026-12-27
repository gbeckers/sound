# Command line tools


## print information to screen

Inspect timing, channels, metadata, and WAVE chunks without writing Python:

```sh
python -m sound info recording.wav
python -m sound info recording.sound.yaml
```
The first command reports the audio file's own information. The second
applies the named sidecar.

## benchmark audio file reading

Benchmark threaded reading as compared to serial reading on the user’s own 
storage system.

```sh
python -m sound benchmark recording.wav
python -m sound bench recording.sound.yaml
```

Use {func}`~.sound.set_read_threads` to change the number of threads `sound` uses for 
reading.

