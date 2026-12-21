# Releasing sound

The [publishing workflow](workflows/publish.yml) builds and checks the
source distribution and wheel. It tests the installed wheel using the
tests from the source distribution. Only publishing a **regular GitHub
release** triggers the PyPI upload. A manual run, a draft, a prerelease
or pushing a tag alone cannot upload a package.

## One-time setup

1. Confirm that you can manage the existing [sound project on PyPI](https://pypi.org/manage/project/sound/).
2. In GitHub **Settings → Environments**, create `pypi`. Restrict deployments
   to release tags matching `v*`. Consider a required reviewer if someone
   is available to approve releases.
3. In the project's PyPI **Publishing** settings, add a
   [GitHub Trusted Publisher](https://docs.pypi.org/trusted-publishers/adding-a-publisher/).

   | Field | Value |
   | --- | --- |
   | Owner | `gbeckers` |
   | Repository | `sound` |
   | Workflow filename | `publish.yml` |
   | Environment | `pypi` |

   The upload job obtains a short-lived credential. No PyPI token is
   needed in the repository.

## Each release

1. Update the version in `pyproject.toml`, the [release notes](../CHANGELOG.md)
   and any version-specific examples. Review the diff, merge and wait for
   the **Test** and **Lint** workflows on the intended commit to pass.
2. On the default branch, open **Actions → Publish to PyPI → Run workflow**.
   Run against the intended release branch. Check that the build passes
   and the publish job is skipped. Download the `distributions` artifact
   and inspect the contents. This rehearsal does not test PyPI authorization.
3. Under **Releases → Draft a new release**, choose the tested commit.
   Use the tag `v` followed by the exact package version, e.g. `v0.3.0`.
   Copy the corresponding changelog section into the release notes, using
   full URLs for links. Verify the target commit again before publishing.
4. Publish the release with the prerelease option off. Check the workflow
   and approve the `pypi` deployment if required. The job publishes the
   distributions built from the release tag. If it fails, check which
   files reached PyPI before retrying.
5. Check the [project page](https://pypi.org/project/sound/) and both
   downloads. In a fresh virtual environment outside the checkout, run
   the following commands with the released version.

   ```sh
   python -m pip install "sound==0.3.0"
   python -m pip check
   python -c "import sound; print(sound.__version__)"
   python -m sound --help
   ```
