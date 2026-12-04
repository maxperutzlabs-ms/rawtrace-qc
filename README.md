# rawtrace-qc

[![CI](https://github.com/maxperutzlabs-ms/rawtrace-qc/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/maxperutzlabs-ms/rawtrace-qc/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/rawtrace-qc)](https://pypi.org/project/rawtrace-qc/)
[![Python versions](https://img.shields.io/pypi/pyversions/rawtrace-qc)](https://pypi.org/project/rawtrace-qc/)

rawtrace-qc creates interactive HTML reports from mass spectrometry raw files, so that you can compare runs and spot problems in them. You select Thermo `.raw` files or Bruker timsTOF `.d` folders in a desktop application, and the report then opens in your browser.

![Dragging five raw files into rawtrace-qc, generating a report and viewing it in the browser](https://raw.githubusercontent.com/maxperutzlabs-ms/rawtrace-qc/media/docs/screenshots/gui-create-report-v1.gif)

*This recording uses traces that rawtrace-qc had already extracted and cached. Your first report takes longer because rawtrace-qc must extract the traces first.*

## Install

rawtrace-qc runs on Windows, Linux, and macOS. We test the desktop application by hand on Windows and Linux, and on macOS only with automated tests.

We recommend [uv](https://docs.astral.sh/uv/getting-started/installation/) because it installs rawtrace-qc in a separate environment and downloads a suitable Python version if necessary:

```bash
uv tool install "rawtrace-qc[gui]"
```

> [!NOTE]
> If Anaconda or another conda distribution is installed on your computer, or the desktop application does not start, install with `uv tool install --managed-python "rawtrace-qc[gui]"`. This makes uv use a Python version that it manages itself instead of the one from conda. See [Troubleshooting](#troubleshooting).

If you prefer pip, you need Python 3.12 or later:

```bash
pip install "rawtrace-qc[gui]"
```

Then start the application with this command:

```bash
rawtrace-qc-gui
```

### Update

rawtrace-qc does not update itself, and running `uv tool install` again does not install a newer version. To update to the latest version, run:

```bash
uv tool upgrade rawtrace-qc
```

uv keeps the extras, such as `gui` or `cli`, that you installed before. With pip, run `pip install --upgrade "rawtrace-qc[gui]"`. See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.

## Set up Thermo support

To read `.raw` files, rawtrace-qc uses a separate program from us called the Thermo tool (`ThermoScanHeaderExtractor`). This program has its own license from Thermo, so you install it and accept the license yourself. You can skip this section if you only use Bruker `.d` folders.

The Thermo tool runs on Windows, on Linux with glibc (for example Ubuntu, Debian, or Fedora, but not Alpine Linux), and on macOS 14 or later.

1. Click the wrench button at the top right of the application. A dot on this button shows that the setup is not complete.
2. Click **Download**.
3. Click **Show license** to read the terms.
4. Click **Accept license** if you agree to the terms. Your acceptance applies to your user account and to this version of the Thermo tool. When an update of rawtrace-qc brings a new version of the Thermo tool, you accept its license once more.
5. Click **Close**.

If your computer has no internet access, use another computer to download the archive file (`.zip` or `.tar.gz`) that the window names. Then copy the file to your computer and click **Install from archive** instead of **Download**.

On macOS, if you extract the Thermo tool by hand instead of installing it with rawtrace-qc, remove the quarantine flag before you use it: `xattr -d com.apple.quarantine <path>`.

![Installing the Thermo tool and accepting its license in rawtrace-qc](https://raw.githubusercontent.com/maxperutzlabs-ms/rawtrace-qc/media/docs/screenshots/gui-setup-thermo-tool-v1.gif)

## Create a report

1. Drag your raw files into the **Selected files** area. Alternatively, click **Choose folder** and then **Scan folder**.
2. Check the files that you want in the report.
3. Select **Temporary** or **Permanent**. The application deletes a temporary report when you close the application, while a permanent report stays in the folder that you choose.
4. Click **Generate report**.

The report opens in your default browser when it is ready. Because rawtrace-qc keeps the extracted traces in a cache, it does not extract the same files again for later reports. It only extracts again when you select an MS level that it has not extracted yet for a file, or one that a file does not contain.

Reports contain MS1 traces by default. To add MS2 traces, or to show only MS2 traces, open Settings with the gear button at the top right and select the MS levels under **Report**. The setting applies to the next report. MS2 traces take extra space in the trace cache, so rawtrace-qc extracts them only when you select them.

If rawtrace-qc cannot use a file, it marks that file with a red cross and creates the report without it. To see the reason, hold the mouse pointer over the file. A file that does not contain the selected MS level is marked in the same way, and it returns when you change the MS level selection.

## Read a report

Each report is one HTML file that you can open without a network connection. The report has these tabs:

- **TIC** shows the total ion current.
- **BPC** shows the base peak chromatogram.
- **Metadata** lists one row for each trace.

![A pairwise report view that compares the TIC of two HeLa QC runs](https://raw.githubusercontent.com/maxperutzlabs-ms/rawtrace-qc/media/docs/screenshots/report-pairwise-v1.png)

You can show the traces of the selected MS level in three views:

- **Overlay** draws the selected traces in one plot.
- **Stacked** gives each selected trace its own plot.
- **Pairwise** compares the reference trace with one other trace. Use the arrow buttons or the arrow keys to move to the next trace.

To compare runs against one specific run, select it as the **Reference trace**. The report then draws that run in red, which is the only trace with this color. In the **Metadata** tab, you can click a column header to sort the rows, and the plots then use the same order.

## Limitations

This release has the following limitations, which we will address in upcoming releases:

- **Command line:** The command-line interface cannot create reports yet, although it can extract traces.
- **MS2 traces:** MS2 traces are off by default and are not very useful yet. You can turn them on in Settings. We are working on a better way to show MS2 data.
- **FAIMS:** rawtrace-qc splits a FAIMS run into one trace for each compensation voltage (CV). This split is not optimal, and a combined view is not available yet.

## Use the command line

The command-line interface extracts traces in batches and sets up the Thermo tool. Install it with the `cli` option:

```bash
uv tool install "rawtrace-qc[cli]"
```

Use `"rawtrace-qc[cli,gui]"` if you want both interfaces. The same options work with `pip install`.

To set up the Thermo tool, run the commands below. The `accept-license` command prints the terms and records your acceptance in one step, so run it only if you agree to them. Your acceptance applies to this version of the Thermo tool, so you accept again after an update that brings a new version. The `show-license` command prints the terms without accepting them, and `status` shows the file in which your acceptance is recorded.

```bash
rawtrace-qc thermo install
rawtrace-qc thermo show-license
rawtrace-qc thermo accept-license
rawtrace-qc thermo status
```

The `extract` command then writes the traces of each raw file as Parquet files:

```bash
rawtrace-qc extract sample.raw run.d
rawtrace-qc extract /data/acquisitions --recursive --output-dir /data/traces
```

Run `rawtrace-qc extract --help` to see all options.

## Use the Python library

The Python library does not need an extra option, so `pip install rawtrace-qc` is sufficient. Unlike the command line, the library can create reports. This example creates a report from Parquet files that the `extract` command wrote:

```python
from pathlib import Path

from rawtrace_qc.processing import process_traces
from rawtrace_qc.report import write_html
from rawtrace_qc.traces import load_trace

traces = [
    load_trace(Path("traces/sample.raw.ms1-trace.parquet")),
    load_trace(Path("traces/sample.raw.msn-trace.parquet")),
]
write_html(process_traces(traces), Path("sample-qc.html"))
```

## Troubleshooting

**The desktop application does not start and reports that PySide6 could not load its libraries**, or shows `ImportError: DLL load failed while importing QtCore`.

A known cause on Windows is that rawtrace-qc was installed on the Python of Anaconda or another conda distribution. Conda brings its own copies of system libraries, which can conflict with those of PySide6. Reinstall rawtrace-qc on a Python that uv manages:

```bash
uv tool install --managed-python --reinstall "rawtrace-qc[gui]"
```

If uv does not know the `--managed-python` option, update uv the way you installed it, for example with `uv self update` for the standalone installer or `pip install -U uv`.

To check which Python rawtrace-qc uses, run `uv tool dir` and open `rawtrace-qc\pyvenv.cfg` in the folder it prints. The `home =` line must point to a folder of uv, not to `anaconda3`, `miniconda3` or another conda folder. Installing the desktop application with `pip install` into a conda environment is not supported, because it can fail in the same way.

## Develop rawtrace-qc

We build rawtrace-qc library-first, so the desktop application and the command-line interface call the same library services. To set up a development environment, clone the repository and install all dependencies with [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/maxperutzlabs-ms/rawtrace-qc.git
cd rawtrace-qc
uv sync --all-extras
```

Run the tests and the code checks with these commands:

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run pyrefly check
```

## License

rawtrace-qc is licensed under the [Apache License 2.0](https://github.com/maxperutzlabs-ms/rawtrace-qc/blob/main/LICENSE). The Thermo tool is a separate program, so it has its own license terms.
