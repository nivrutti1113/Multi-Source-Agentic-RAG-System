# Transformer (deep learning)

- **Source Type**: Public Technical Documentation (Wikipedia)
- **Topic**: Transformer (deep learning)
- **URL**: https://en.wikipedia.org/wiki/Transformer_(deep_learning)

## Overview

In deep learning, the transformer is a family of artificial neural network architectures based on the multi-head attention mechanism, in which input data such as text, images, or audio is  converted to a sequence of numerical representations called tokens, and each token is converted into a vector through an embedding layer. At each layer, each token is then contextualized within the scope of the context window with other (unmasked) tokens via a parallel multi-head attention mechanism, allowing the signal for key tokens to be amplified and less important tokens to be diminished. Because self-attention is permutation-equivariant, transformers typically add static or learned positional encodings to capture token order. Causal masking also provides an implicit positional signal.
Because transformers do not process tokens one at a time, their computations can be parallelized across sequence positions during training more readily than those of recurrent neural networks like long short-term memory (LSTM). Later variations have been widely adopted for training large language models (LLMs) on large (language) datasets.

The original version of the transformer architecture was proposed in the...
