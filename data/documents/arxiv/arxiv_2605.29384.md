# Latent Terms: Dense Retrievers Contain Trivially Extractable BM25-ready Zipfian Vocabularies

- **Source Type**: arXiv Preprint
- **arXiv ID**: `2605.29384v1`
- **Published**: 2026-05-28
- **Categories**: cs.IR, cs.AI, cs.CL
- **Authors**: Benjamin Clavié, Sean Lee, Aamir Shakir, Makoto P. Kato
- **URL**: http://arxiv.org/abs/2605.29384v1

## Abstract

We propose Latent Terms, a method revealing that models trained for dense retrieval, whether single- or multi-vector, learn representations that can trivially be decomposed into retrieval-ready sparse features. When trained on frozen retrievers, Sparse Autoencoders without any retrieval-specific adjustments extract a latent vocabulary with approximately Zipfian collection statistics, directly suitable for classical sparse retrieval scoring via BM25. This approach enables sparse retrieval while requiring no learned expansion objective or sparse retrieval supervision whatsoever, and can be readily applied to any dense retriever. Latent Terms is able to match or outperform single-vector scoring methods from its own base model as well as comparable SPLADE variants. In addition, it substantially outperforms its base model on LIMIT, a task specifically designed to highlight the failures of single-vector retrieval. Overall, our results highlight that neural retrievers contain more expressive and indexable structure than their default scoring functions expose, but that other methods can nonetheless be leveraged.
