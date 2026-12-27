# Installing

Install from PyPI with Python 3.12 or newer:

```sh
python -m pip install "sound"
```

To install an exact release, specify the version: 

```sh
python -m pip install "sound=0.3.1"
```

See the [release notes](https://github.com/gbeckers/sound/blob/main/CHANGELOG.md) before upgrading existing projects.

Installing `sound` also installs NumPy, PyYAML (for sidecars), and
[soundfile](https://python-soundfile.readthedocs.io) (for formats other than uncompressed WAVE, through 
libsndfile). On Windows, `tzdata` supplies the time zone database 
for names such as `Europe/Amsterdam`.

## Development version

To try the latest code on the main branch, install from GitHub with Git
available on your system.

```sh
python -m pip install "sound @ git+https://github.com/gbeckers/sound@main"
```

## For development

```sh
git clone https://github.com/gbeckers/sound
cd sound
python -m pip install -e ".[dev,docs]"
python -m pytest
python -m sphinx -b html docs docs/_build/html
```
