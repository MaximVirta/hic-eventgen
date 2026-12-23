#!/bin/bash
#SBATCH --job-name=BA-AuAuUU-longrun-Jenni
#SBATCH --account=Project_2003112
#SBATCH --time=36:00:00
#SBATCH --mem-per-cpu=750M
#SBATCH --nodes=1
#SBATCH --array=0-199
#SBATCH --cpus-per-task=384
#SBATCH --signal=TERM@120
#SBATCH --partition=medium
#SBATCH --mail-user=maxim.virta@cern.ch
#SBATCH --mail-type=BEGIN,END,FAIL
#SBATCH --output=/scratch/project_2003155/hydro_running/AuAuUU_run/%j.out

export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/projappl/project_2003112/lib/root/lib
source /scratch/project_2003112/hydro/hic-eventgen/build/bin/activate
#root for live analysis
source /projappl/project_2003112/lib/root/bin/thisroot.sh

#run max number of events in parallel, also parallelizing the serial code instead of just the hydro portion
export OMP_NUM_THREADS=1

export VIRTUAL_ENV=/scratch/project_2003112/hydro/hic-eventgen/build/
export PATH=$VIRTUAL_ENV/bin:$PATH
export XDG_DATA_HOME=$VIRTUAL_ENV/share

echo Launching scheduler.
#timeout -s INT -k 12m 3.75h python3 -u ../ParallelBA.py configs/BA_MultiSystem_MAP.json
timeout -s INT -k 15m 35.5h python3 -u ../ParallelBA.py configs/BA_AuAuUU_production.json
