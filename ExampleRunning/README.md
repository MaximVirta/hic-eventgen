# Example running: Au+Au / U+U Bayesian analysis

This folder is a working example for launching `ParallelBA.py` on a SLURM cluster. Each worker picks a design point, generates events with `run-events`, and writes results under `outputDir`.

Centrality determination and production are separate runs. After centrality determination finishes, run `sort_oneParam.py` to build the centrality cuts that production analysis uses.

Production analysis is the `main_reduced` driver from [JCORRAN](https://github.com/MaximVirta/JCORRAN), in that repository's [`ExampleRunning`](https://github.com/MaximVirta/JCORRAN/tree/main/ExampleRunning) folder. `ParallelBA.py` calls that binary after each production batch and writes the ROOT files.

## Contents

- `design_AuAu_UU_BA/` — 1200 design points (`0000.txt`–`1199.txt`). Filenames are integer labels passed to the analysis as `--param`. Points `0000`–`0499` and `1000`–`1099` are Au+Au; `0500`–`0999` and `1100`–`1199` are U+U.
- `configs/BA_AuAuUU_centdet.json` — centrality-determination run (`centDet: true`). Writes `.dat` files.
- `configs/BA_AuAuUU_production.json` — production run with live JCORRAN analysis. Writes ROOT files.
- `sort_oneParam.py` — reads the centrality-determination `.dat` files for one design point and writes midrapidity and forward centrality cuts.
- `ParallelBA_LongRun.sbatch` — example SLURM job. The checked-in script runs the production config.

## Requirements

- hic-eventgen installed into a Python virtual environment (see [local usage](../local/README.md)). The environment must provide `numpy`, `h5py`, `freestream`, and `frzout`, and the compiled models (`trento`, `osu-hydro`, UrQMD afterburner).
- `modelBinDir` must contain `runEvents.py` (a symlink to `models/run-events` is enough). `ParallelBA.py` imports `runEvents` from that directory.
- `XDG_DATA_HOME` set to `<environment>/share` so `osu-hydro` can find its data files.
- Writable `/dev/shm` for per-task work directories.
- `sort_oneParam.py` needs `numpy` and `tqdm`.
- For production (`centDet: false`): [ROOT](https://root.cern.ch/), HDF5, a C++ compiler, and a built [JCORRAN](https://github.com/MaximVirta/JCORRAN) library plus the `main_reduced` binary from [`JCORRAN/ExampleRunning`](https://github.com/MaximVirta/JCORRAN/tree/main/ExampleRunning). The sbatch script also adds the ROOT libraries to `LD_LIBRARY_PATH`.
- SLURM, if you submit `ParallelBA_LongRun.sbatch`. The example requests one full node (`--cpus-per-task=384`) and matches `cpuCount` in the configs.

## JCORRAN analysis

Clone and build [JCORRAN](https://github.com/MaximVirta/JCORRAN) before the production run:

```bash
git clone https://github.com/MaximVirta/JCORRAN.git
export PATH="/absolute/path/to/JCORRAN/bin:$PATH"
createJCORRANlib
```

Then build the production driver in [`ExampleRunning`](https://github.com/MaximVirta/JCORRAN/tree/main/ExampleRunning):

```bash
cd JCORRAN/ExampleRunning
# Update the HDF5 include/lib paths in the Makefile, and the library paths in deps.sh, for this machine.
source deps.sh
make
```

`make` produces `main_reduced`. That is the executable `anaBin` must point to. The Makefile also links `JCORRANdict_rdict.pcm` from the JCORRAN `lib` directory; keep that file next to the binary when the job runs.

`ParallelBA.py` invokes `main_reduced` with the same flags the driver documents: `-s` is the centrality CSV, `--binning` is the binning mode (`UU_cent` in this example), `--forwardCent` / `--forwardCentBinning` enable the forward table, and `--param` selects the design-point row. Sample tables, including `AuAuUU_BA_cents.csv` and `AuAuUU_BA_forward_cents.csv`, live in [`ExampleRunning/src/dependencies`](https://github.com/MaximVirta/JCORRAN/tree/main/ExampleRunning/src/dependencies). After `sort_oneParam.py`, point `binning` and `forwardBinning` at the newly built CSVs, or copy those files into that dependencies folder.

## Before you run

The configs and sbatch file use cluster paths from the original run. Update at least:

- `modelBinDir`, `designDir`, `outputDir`, `anaBin`, and the binning CSV paths in both JSON files
- `VIRTUAL_ENV`, the `activate` / `thisroot.sh` sources, `--account`, `--mail-user`, and `--output` in the sbatch file
- the `python3` invocation so it points at `ParallelBA.py` (in this repository that file lives in `models/`)

Point `designDir` at `design_AuAu_UU_BA/` (or a copy of it). Set `anaBin` to the built `JCORRAN/ExampleRunning/main_reduced`. Set `cpuCount` to the number of cores you actually allocate. Give centrality determination and production different `outputDir` values, as the example configs already do.

Check a config before submitting:

```bash
python3 ../models/check-config.py configs/BA_AuAuUU_centdet.json
python3 ../models/check-config.py configs/BA_AuAuUU_production.json
```

A viable config prints `config is viable`.

## How to run

Activate the environment first:

```bash
export VIRTUAL_ENV=/path/to/hic-eventgen/build
export PATH=$VIRTUAL_ENV/bin:$PATH
export XDG_DATA_HOME=$VIRTUAL_ENV/share
export OMP_NUM_THREADS=1
```

`ParallelBA.py` keeps submitting tasks until it is interrupted (`SIGINT` / `SIGTERM`). The sbatch script uses `timeout` so the job stops cleanly before the wall-time limit.

### 1. Centrality determination

Run this step on its own, with `configs/BA_AuAuUU_centdet.json`:

```bash
python3 -u ../models/ParallelBA.py configs/BA_AuAuUU_centdet.json
```

To submit it with SLURM, point `ParallelBA_LongRun.sbatch` at the centrality-determination config and submit that job. Wait until the run has produced enough events for every design point.

Results are written under `outputDir/<design-label>/` as `results-<label>-<task>-<uid>.dat`.

### 2. Build centrality cuts with `sort_oneParam.py`

Run this after centrality determination and before production. Create the output directory first; the script writes into `{system}_cents/` and does not create it.

```bash
mkdir -p AuAuUU_cents
seq -w 0000 1199 | xargs -I% -P32 python3 sort_oneParam.py AuAuUU /path/to/centdet/outputDir %
```

`sort_oneParam.py` takes three arguments: a label used for the output directory, the centrality-determination `outputDir`, and one design-point label. For each point it reads `<centdet-outputDir>/<label>/*.dat` and writes:

- `AuAuUU_cents/max_cents_<label>.csv`
- `AuAuUU_cents/max_cents_forward_<label>.csv`
- `AuAuUU_cents/fullOutput_<label>.txt`

Concatenate the per-point files, in design-point order, into the combined CSVs that `main_reduced` reads:

```bash
cd AuAuUU_cents
for f in max_cents_{0000..1199}.csv; do cat "$f"; echo; done > AuAuUU_BA_cents.csv
for f in max_cents_forward_{0000..1199}.csv; do cat "$f"; echo; done > AuAuUU_BA_forward_cents.csv
```

Set `binning` and `forwardBinning` in `configs/BA_AuAuUU_production.json` to those combined files. The JCORRAN copies of the same filenames are in [`ExampleRunning/src/dependencies`](https://github.com/MaximVirta/JCORRAN/tree/main/ExampleRunning/src/dependencies).

### 3. Production

Run production only after JCORRAN is built and the centrality cuts are in place:

```bash
python3 -u ../models/ParallelBA.py configs/BA_AuAuUU_production.json
```

or submit the production sbatch job:

```bash
sbatch ParallelBA_LongRun.sbatch
```

Each production task writes an HDF5 particle file, then `main_reduced` analyses it. Results are written under `outputDir/<design-label>/` as `AnalysisResults-<label>-<task>-<uid>.root`.
