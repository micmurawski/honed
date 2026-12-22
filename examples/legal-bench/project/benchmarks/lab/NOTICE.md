# Notices

`benchmark.json` pins Harvey's Legal Agent Benchmark; its tasks, its system prompt and its skills are fetched from the
source at that commit, never committed here.

- **Source:** https://github.com/harveyai/harvey-labs at `d2c8fbbb91f381591e27ce7ed08d2a22969b0a00`.
  MIT License, Copyright (c) 2026 Harvey AI.

`split.json` holds the dev and test task ids of the harness-optimization study
(https://huggingface.co/spaces/joelniklaus/harness-optimization). They come from
`legal_agent_bench/splits/lab_split.json` in https://github.com/JoelNiklaus/harness-optimization, MIT License,
Copyright (c) 2026 Yoonho Lee:

> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
> documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
> rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
> persons to whom the Software is furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
> Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
> WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
> COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
> OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

The LAB tasks are public. Models may have seen them in training; a score on them is a comparison between
configurations, not a clean measure of a model.
