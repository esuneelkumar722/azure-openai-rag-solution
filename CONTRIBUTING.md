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

## Questions?

- Check [Troubleshooting](docs/troubleshooting.md) for common issues
- Read the [Codebase Guide](docs/codebase.md) to understand the code structure
- Open an issue for bugs or feature requests
