Prepare the release of honed whose version is given under Inputs. Do not tag, push or publish: a person does that
after approving.

1. Read CHANGELOG.md's "## Unreleased" section. If it is empty or missing, finish with blocked. If it holds a
   breaking change (something removed or changed incompatibly) and the version is only a patch bump over
   project.version in pyproject.toml, finish with blocked and say why.
2. Check that the tag v<version> does not exist yet (`git tag -l`).
3. Set project.version in pyproject.toml to the version, and rename "## Unreleased" to "## <version>".
4. Run the tests, the lint command and the docs build.
5. Write .factory/RELEASE.md: the version and why that bump, the changelog section, what the checks printed, and the
   exact commands to publish from docs/development/releases.md with this version filled in.
