# African Voice AI SDK: Swahili Model Fine-Tuning Guide (CINECA Leonardo)

This guide provides step-by-step instructions for community contributors to fine-tune Automatic Speech Recognition (ASR) models (specifically Whisper) for Swahili using the **CINECA Leonardo** supercomputer GPU infrastructure.

## 1. Prerequisites & Access

Before you begin, ensure you have:
*   An active account on the CINECA Leonardo cluster.
*   An approved project allocation (compute hours) for the AI Hub.
*   A Hugging Face account with a read/write access token.

## 2. Environment Setup

Log in to the Leonardo login node via SSH:

```bash
ssh username@login.leonardo.cineca.it
```

### Load Required Modules

Leonardo uses a module system to manage software. Load the necessary Python and CUDA modules:

```bash
module purge
module load profile/deeplrn
module load python/3.10.8--gcc--11.3.0
module load cuda/11.8
```

### Create a Virtual Environment

Set up a dedicated workspace for the fine-tuning pipeline on the `scratch` partition (which has faster I/O than the `home` partition):

```bash
cd $CINECA_SCRATCH
mkdir voicera_finetuning && cd voicera_finetuning
python -m venv venv
source venv/bin/activate

# Install Hugging Face ecosystem and Audio tools
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118
pip install transformers datasets accelerate evaluate librosa soundfile jiwer wandb
```

## 3. Data Preparation

We recommend using the **Mozilla Common Voice (Swahili)** dataset or custom datasets curated by the African Voice AI Hub.

Create a script `prepare_data.py`:

```python
from datasets import load_dataset, Audio

# Load Swahili dataset (Common Voice)
dataset = load_dataset("mozilla-foundation/common_voice_13_0", "sw", use_auth_token=True)

# Remove unnecessary columns
dataset = dataset.remove_columns(["accent", "age", "client_id", "down_votes", "gender", "locale", "segment", "up_votes"])

# Resample to 16kHz (required for Whisper)
dataset = dataset.cast_column("audio", Audio(sampling_rate=16000))

# Save processed dataset to scratch
dataset.save_to_disk("./processed_swahili_dataset")
```

Run this script on a compute node or an interactive job.

## 4. Fine-Tuning Script

We use the Hugging Face `Seq2SeqTrainer` to fine-tune `openai/whisper-small` for Swahili. Create a file named `train_whisper.py` containing your training loop. 

*Key hyperparameter recommendations for Leonardo's A100 GPUs:*
*   `per_device_train_batch_size=16`
*   `gradient_accumulation_steps=2`
*   `learning_rate=1e-5`
*   `fp16=True`

*(Ensure your script handles saving checkpoints and pushing to the Hugging Face Hub using `push_to_hub=True`)*

## 5. Submitting the SLURM Batch Job

Leonardo uses SLURM for job scheduling. To run your fine-tuning script across multiple GPUs, create a SLURM batch script named `finetune_job.slurm`:

```bash
#!/bin/bash
#SBATCH --job-name=swahili_asr_finetune
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=8
#SBATCH --gres=gpu:4            # Request 4 A100 GPUs
#SBATCH --time=24:00:00         # 24 hours max
#SBATCH --partition=boost_usr_prod
#SBATCH --account=<YOUR_PROJECT_ACCOUNT_ID>

# Load modules
module purge
module load profile/deeplrn
module load python/3.10.8--gcc--11.3.0
module load cuda/11.8

# Activate environment
source $CINECA_SCRATCH/voicera_finetuning/venv/bin/activate

# Login to wandb and huggingface (ensure tokens are set in environment variables)
wandb login $WANDB_API_KEY
huggingface-cli login --token $HF_TOKEN

# Launch distributed training via Accelerate
accelerate launch --multi_gpu --num_processes=4 train_whisper.py
```

Submit the job to the cluster:

```bash
sbatch finetune_job.slurm
```

You can monitor your job's progress using:
```bash
squeue -u $USER
tail -f slurm-<job_id>.out
```

## 6. Evaluation and Contribution

Once training is complete, the model weights will be saved to your specified output directory and (if configured) pushed to the Hugging Face Hub.

1.  **Evaluate:** Run the model against the standard Swahili test split and calculate the Word Error Rate (WER).
2.  **Plugin Integration:** Follow the SDK documentation to swap out the default ASR model ID with your new fine-tuned Hugging Face repository ID.
3.  **Pull Request:** Submit a Pull Request to the main SDK repository with your evaluation benchmarks (in `EVALUATION_REPORT.md`) to have your model adopted as the new standard Swahili default.
