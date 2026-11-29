#!/bin/bash
# Whisper workers for the fine-tuning videos (train.csv), one per allocated GPU. Any
# number of these jobs share one queue (transcribe_train.py); give partition, node,
# GPUs and time on sbatch. As a condo guest only 2 jobs may run at once, so take the
# A100s as 2 jobs x 2 GPUs:
#   sbatch -p oignat_lab -w oignat01 -t 7-00:00:00 slurm/transcribe_train.sh
#   sbatch -p condo -w dmlab02 --gres=gpu:2 --cpus-per-task=16 --mem=64G -t 2-00:00:00 --requeue slurm/transcribe_train.sh
# A preempted or timed-out job loses only the videos it was on; the next worker restarts them.
#SBATCH --job-name=whisper-train
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --output=/WAVE/projects/oignat_lab/Catherine/MedicalQA-train/logs/%x-%j.out
#SBATCH --open-mode=append

W=${TRAIN_WORKDIR:-/WAVE/projects/oignat_lab/Catherine/MedicalQA-train}
export PATH="$W/venv/bin:$PATH"
export WHISPER_DOWNLOAD_ROOT=/WAVE/datasets/oignat_lab/WHISPER_LARGE_V3
echo "=== $(date) job $SLURM_JOB_ID on $(hostname), restart ${SLURM_RESTART_COUNT:-0}, GPUs ${CUDA_VISIBLE_DEVICES}"
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader

IFS=, read -ra GPUS <<< "${CUDA_VISIBLE_DEVICES:-0}"
pids=()
for slot in "${!GPUS[@]}"; do
  CUDA_VISIBLE_DEVICES=${GPUS[$slot]} WORKER_SLOT=$slot \
    python -u "$W/transcribe_train.py" --root "$W" "$@" &
  pids+=($!)
done
# Slurm signals this shell on preemption/time limit: pass it on so each worker
# releases the video it is on, then wait for them to exit.
trap 'kill -TERM "${pids[@]}" 2>/dev/null; wait' TERM INT
wait
