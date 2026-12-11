# Discounted cumulative gain

- **Source Type**: Public Technical Documentation (Wikipedia)
- **Topic**: Discounted cumulative gain
- **URL**: https://en.wikipedia.org/wiki/Discounted_cumulative_gain

## Overview

Discounted cumulative gain (DCG) is a measure of ranking quality in information retrieval. It is normalized so that it is comparable across queries, giving Normalized DCG (nDCG or NDCG). (N)DCG is used to measure effectiveness of search engine algorithms, recommender systems and related applications. Using a graded relevance scale of documents in a search-engine result set, DCG sums the usefulness, or gain, of the results discounted by their position in the result list. NDCG is DCG normalized by the maximum possible DCG of the result set when ranked from highest to lowest gain, thus adjusting for the different numbers of relevant results for different queries.


== Overview ==
Two assumptions are made in using DCG and its related measures.

Highly relevant documents are more useful when appearing earlier in a search engine result list (have higher ranks)
Highly relevant documents are more useful than marginally relevant documents, which are in turn more useful than non-relevant documents.


=== Cumulative Gain ===
DCG is a refinement of a simpler measure, Cumulative Gain (CG). Cumulative Gain is the sum of the graded relevance values of all results in a search result list. CG does not take...
