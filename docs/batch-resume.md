# Resume a batch

Add `--resume` to a CLI conversion when downloading or transcribing the same source twice would be expensive. Use the same output directory when continuing the batch.

```bash
mde convert --resume --batch inputs.txt -o ./notes
```

The batch file contains one URL or local path per line. If one item fails, the CLI continues with the remaining items and returns a nonzero exit status. Fix the failed item and run the command again. Standard output has one Markdown path per successful input in batch order, including reused exports. Reuse messages go to standard error.

## Try it offline

From the repository root, use a fresh output directory and run these two commands.

```bash
mde convert examples/demo.vtt --resume -o ./resume-demo
mde convert examples/demo.vtt --resume -o ./resume-demo
```

The first command writes Markdown, JSON and SRT. The second verifies the files, prints the same path and skips conversion. This example needs neither network access nor a speech model.

## When a result is reusable

- Local files match by filename and SHA-256 of their bytes. Replacing a recording invalidates its previous result even if the name and size stay the same. Hashing reads the input once on every invocation.
- Remote inputs match the exact URL, including query parameters. A hit reuses the saved snapshot without contacting the platform. To fetch changes at the same URL, start a fresh resume output directory.
- The key includes the mdeverything version, language, speech model, notes setting, configured Ollama model and endpoint when notes are enabled, and a fingerprint of the supplied cookie file for URLs. Changes to runtime dependencies or server-side model weights at the same name do not invalidate the snapshot.
- Each successful export has a local receipt listing its output directory and SHA-256 hashes for all expected documents. Timed transcripts require Markdown, JSON and SRT. Articles require Markdown and JSON. Missing or edited exports trigger a fresh numbered folder and preserve your edits. Outputs from earlier runs without `--resume` have no receipt and are preserved.
- A per-input file lock coordinates overlapping resume processes using the same output directory. The receipt is atomically published after all files are written. An interruption during export can leave an untracked folder. The next invocation converts that item again. This resumes at input boundaries, so a single interrupted transcription restarts from the beginning.
- If requested Ollama notes fail, the transcript still exports and a later resume invocation can retry notes by converting the item again.

Receipts and lock files live under `.mde-resume/` in the output directory. The checkpoint key is a digest; the receipt stores the output folder name and artifact hashes. Raw URLs and cookie data are not fields in this index. The documents themselves retain source evidence, including the URL of a remote source. Removing the index after all jobs finish drops the checkpoints and leaves the documents in place. Without `--resume`, the CLI keeps its original behavior of creating a new output directory for each conversion.

## Measured on the included recording

Five pairs of CLI runs on an Apple M1 Pro, macOS 27.2.1, Python 3.11.13 and the locally cached Whisper Base model gave these median wall times. Each pair used a fresh output directory and a new process for each invocation. The original speech fixture is 11.00 seconds long.

| Run | Work performed | Median |
| --- | --- | ---: |
| First conversion | Verify model, decode, transcribe with Metal, write exports and receipt | 0.757 s |
| Rerun | Hash recording and exports, return existing Markdown path | 0.056 s |

To repeat, time the command below twice with the same output directory, then use a different empty directory for the next pair. These measurements include CLI startup. Larger inputs require more time to hash; model, storage and machine affect the result.

```bash
time mde convert tests/fixtures/original-speech.wav --language en --model base --resume -o ./trial-1
```
