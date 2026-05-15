# Contributing

Thank you for your interest in contributing to the Azure OpenAI RAG Solution. This document explains how to get started, submit changes, and follow the project's conventions.

## Getting Started

1. **Fork** the repository and clone your fork
2. Follow [Getting Started](docs/getting-started.md) to set up your development environment
3. Create a feature branch from `main`

```bash
git checkout -b feature/your-feature-name
```

## Development Setup

```bash
# Install Python dependencies in editable mode with dev extras
pip install -e ".[dev]"

# Install frontend dependencies
cd app/frontend && npm install --legacy-peer-deps

# Copy .env.sample and fill in your Azure resource values
cp .env.sample .env
```

See [Getting Started](docs/getting-started.md) for full setup instructions including Azure resource provisioning.

## Branch Naming

| Prefix | Purpose | Example |
|--------|---------|---------|
| `feature/` | New functionality | `feature/add-pdf-preview` |
| `fix/` | Bug fixes | `fix/chunker-overlap-calculation` |
| `docs/` | Documentation only | `docs/update-api-reference` |
| `refactor/` | Code restructuring (no behavior change) | `refactor/simplify-retriever` |
| `test/` | Test additions or fixes | `test/add-crag-unit-tests` |

## Commit Messages

Use clear, descriptive commit messages:

```
<type>: <short description>

<optional body explaining why, not what>
```

**Types:** `feat`, `fix`, `docs`, `test`, `refactor`, `ci`, `chore`

**Examples:**
```
feat: add PDF page-level citation links
fix: handle empty search results in CRAG gate
docs: document rate limiting configuration
test: add unit tests for parent-child chunking
ci: add pip-audit to safety gate
```

## Code Quality

All checks must pass before submitting a PR:

```bash
# Run all checks (or use individual commands)
make lint              # ruff (Python) + tsc --noEmit (TypeScript)
make test              # All tests (backend + frontend)

# Individual checks
make test-unit         # Python unit tests (no Azure needed)
make test-integration  # Python integration tests (mocked Azure)
make test-frontend     # Frontend vitest tests
```

### Python

- **Linter:** [ruff](https://docs.astral.sh/ruff/) — runs `ruff check app/backend tests`
- **Type checker:** [pyright](https://github.com/microsoft/pyright) — config in `pyrightconfig.json`
- **Style:** Follow existing patterns. No docstrings required on internal functions. Type hints encouraged but not enforced on every function.

### TypeScript

- **Type checker:** `tsc --noEmit` — config in `tsconfig.json`
- **Tests:** vitest — run with `npx vitest run` from `app/frontend/`

## Pull Request Process

1. **Ensure all checks pass locally** before opening a PR
2. **Fill in the PR description** — explain what changed and why
3. **Keep PRs focused** — one feature or fix per PR
4. **Update documentation** if your change affects user-facing behavior, configuration, or APIs
5. **Add tests** for new functionality

### PR checklist

- [ ] `make lint` passes
- [ ] `make test` passes
- [ ] Documentation updated (if applicable)
- [ ] `.env.sample` updated (if new env vars added)
- [ ] `docs/features.md` updated (if new feature flag added)

## Adding a New Feature Flag

Feature flags follow a consistent pattern. When adding a new flag:

1. Add the setting to `app/backend/core/config.py` (`Settings` class) with a default value
2. Add the env var to `.env.sample` with a comment explaining what it does
3. Add the Terraform variable to `infra/variables-feature-flags.tf`
4. Add the env var mapping to `infra/locals-app-env.tf`
5. Expose in the `/v1/config` endpoint if the frontend needs it (`api/config_endpoint.py`)
6. Document in `docs/features.md` following the existing pattern (theory, code effect, enable instructions, test command)

## Adding a New API Endpoint

1. Create or edit the route file in `app/backend/api/`
2. Register the router in `app/backend/app.py` under the `/v1` prefix
3. Add request/response models in `app/backend/models/`
4. Add the endpoint to `docs/api-reference.md` with a curl example
5. Add tests in `tests/unit/` or `tests/integration/`

## Adding a New Terraform Module

1. Create a directory under `infra/modules/<module_name>/` with `main.tf`, `variables.tf`, `outputs.tf`
2. Add a `README.md` in the module directory (see existing modules for the format)
3. Call the module from `infra/main.tf`
4. Add any feature flags to `infra/variables-feature-flags.tf`
5. Map outputs to env vars in `infra/locals-app-env.tf` if the app needs them
6. Add RBAC role assignments in `infra/main.tf` if the managed identity needs access
7. Update `docs/azure-services.md` and `docs/deployment.md`

## Dependency Management

This project uses two dependency files:

| File | Purpose | When to update |
|------|---------|----------------|
| `pyproject.toml` | **Source of truth** — defines all Python dependencies with version ranges. Used for local development (`pip install -e ".[dev]"`) | When adding/removing/updating a dependency |
| `requirements.txt` | **Docker mirror** — flat list of the same core + cosmos + speech dependencies. Used by the Dockerfile for faster, reproducible Docker builds without needing the project's `pyproject.toml` | Keep in sync with `pyproject.toml` after changes |

When adding a new Python dependency:
1. Add it to `pyproject.toml` under `[project.dependencies]` (or the appropriate optional group)
2. Add the same version constraint to `requirements.txt`
3. If it's an optional feature dependency, add it to the correct `[project.optional-dependencies]` group

## Cutting a Release

Releases follow [Semantic Versioning](https://semver.org/) (MAJOR.MINOR.PATCH) and are documented in `CHANGELOG.md` following the [Keep a Changelog](https://keepachangelog.com/) format.

### When to cut a release

- **Patch** (`v0.1.1`) — bug fixes only, no new features
- **Minor** (`v0.2.0`) — new features, backward-compatible
- **Major** (`v1.0.0`) — breaking changes (API changes, config changes, schema changes requiring migration)

### Release process

**1. Update CHANGELOG.md**

Move items from `[Unreleased]` to a new version heading:

```markdown
## [Unreleased]

---

## [0.2.0] - 2026-06-15

### Added
- HyDE retrieval support
- CRAG relevance gate

### Fixed
- Chunker overlap calculation for multi-page PDFs
```

**2. Commit the CHANGELOG change**

```bash
git add CHANGELOG.md
git commit -m "chore: release v0.2.0"
```

**3. Create an annotated tag**

Annotated tags (with `-a`) include author, date, and message — these are the standard for releases:

```bash
git tag -a v0.2.0 -m "v0.2.0 — HyDE + CRAG support"
```

**4. Push the commit and tag**

```bash
git push origin main
git push origin v0.2.0
```

**5. Create a GitHub Release (recommended)**

This makes the release downloadable and subscribable:

```bash
# Option A: GitHub CLI (if installed)
gh release create v0.2.0 --title "v0.2.0" --notes-from-tag

# Option B: Web UI
# Go to https://github.com/<your-username>/azure-openai-rag-solution/releases/new
# Select tag: v0.2.0
# Release title: v0.2.0
# Copy-paste the CHANGELOG section for this version
# Click "Publish release"
```

### What happens when you push a tag

- ✅ Tag appears under "Tags" in GitHub
- ✅ Enables rollback by version (`git checkout v0.2.0`)
- ✅ Docker images can be tagged with version (`:v0.2.0` instead of just `:latest`)
- ❌ Does NOT trigger CI/CD (the pipeline triggers on `workflow_dispatch` only)
- ❌ Does NOT deploy anything to Azure

Deployment is still manual via Actions → CI / CD → Run workflow.

### If you tagged the wrong commit

```bash
# Delete local tag
git tag -d v0.2.0

# Delete remote tag (if already pushed)
git push origin :refs/tags/v0.2.0

# Re-tag the correct commit and re-push
git tag -a v0.2.0 -m "v0.2.0 — HyDE + CRAG support"
git push origin v0.2.0
```

## Questions?

- Check [Troubleshooting](docs/troubleshooting.md) for common issues
- Read the [Codebase Guide](docs/codebase.md) to understand the code structure
- Open an issue for bugs or feature requests
