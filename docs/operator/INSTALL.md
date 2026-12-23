# Install

Use Python 3.12 or newer. Choose a host integration after installing the runtime.

## Install from a checkout

From the repository root, create and activate a virtual environment, then install the runtime.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock.txt
python -m pip install --no-deps -e .
architect-runtime --version
```

On PowerShell, activate with `.\.venv\Scripts\Activate.ps1`. Keep the environment and checkout at their installed paths while the host uses them.

## Claude Code

Open your project and launch Claude Code from the activated environment.

```bash
claude --plugin-dir /absolute/path/to/architect-agent-framework
```

The plugin's MCP configuration invokes `python3`. Ensure it resolves to the Python environment containing the runtime dependencies (on Windows, verify `python3` is not the Microsoft Store alias, or activate your virtual environment before launching). Check the host's MCP status and run `/architect-onboard` in the project.

## DeepSeek Harness

From the activated environment, preview the change to the DSH home patch, then install it.

```bash
architect-runtime install --harness dsh --dry-run
architect-runtime install --harness dsh
```

Restart DSH once. To remove the managed entry, run `architect-runtime install --harness dsh --uninstall`. A conflicting manual entry is left untouched.

## Other hosts

See [Harness Onboarding](HARNESS_ONBOARDING.md) for host-specific MCP registration and support limits. Check the host's configuration before adding an entry. The server command is `architect-runtime mcp --harness <id>` when the runtime is on the host's PATH.

## Source code harvesting

Stage 1 requires CodeGraph 1.6.5 to index source code. Document-only workspaces can proceed without it. With Node.js and npm installed, you can install the pinned CLI in a separate directory.

On POSIX shells

```bash
npm install --prefix "$HOME/.local/share/aaf-codegraph" --no-save @colbymchenry/codegraph@1.6.5
export AAF_CODEGRAPH_BIN="$HOME/.local/share/aaf-codegraph/node_modules/.bin/codegraph"
"$AAF_CODEGRAPH_BIN" --version
```

On PowerShell

```powershell
$toolRoot = Join-Path $HOME '.local\share\aaf-codegraph'
npm.cmd install --prefix $toolRoot --no-save @colbymchenry/codegraph@1.6.5
$env:AAF_CODEGRAPH_BIN = Join-Path $toolRoot 'node_modules\.bin\codegraph.cmd'
& $env:AAF_CODEGRAPH_BIN --version
```

The version command must print `1.6.5`. Make the environment variable available to the host process, or configure `codegraph_bin` in the workspace or user configuration. See [Rail Configuration](RAIL_CONFIGURATION.md) for precedence.

## Isolated bundle installation

To build and install an isolated environment, run these commands from the checkout.

```bash
python scripts/build_plugin_bundle.py
python install.py --agent claude --workspace /path/to/your-project
```

Platform wrappers (`./install.sh` on POSIX and `.\install.ps1` on PowerShell) locate Python and forward flags directly to `install.py`.

The installer places the bundle and environment under `--dest` (default `~/.architect`), checks the workspace and runs diagnostics. Host registration still requires the appropriate host steps above. Review the install output for the interpreter path. For DSH, use the installed runtime to run the two registration commands above. An existing installation requires `--force` to replace it.

A wheel can also be built with `python scripts/package_wheel.py` and installed into a virtual environment with pip. The wheel alone does not register a host.

## Next steps

Run `architect-runtime --workspace /path/to/your-project doctor --harness <id>` to check the workspace. Continue with [First Run](FIRST_RUN.md). See [Data Retention](DATA_RETENTION.md) for write locations and [Upgrade](UPGRADE.md) before replacing an installation.
