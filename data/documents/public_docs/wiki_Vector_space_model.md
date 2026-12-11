# Vector space model

- **Source Type**: Public Technical Documentation (Wikipedia)
- **Topic**: Vector space model
- **URL**: https://en.wikipedia.org/wiki/Vector_space_model

## Overview

Vector space model (VSM) or term vector model is an algebraic model for representing text documents (or more generally, items) as vectors such that the distance between vectors represents the relevance between the documents. It is used in information filtering, information retrieval, indexing and relevance rankings.  Its first use was in the SMART Information Retrieval System.


== Definitions ==
In this section we consider a particular vector space model based on the bag-of-words representation. Documents and queries are represented as vectors.

dj=(w1,j,w2,j,…,wn,j)
q=(w1,q,w2,q,…,wn,q)
Each dimension corresponds to a separate term. If a term occurs in the document, its value in the vector is non-zero. Several different ways of computing these values, also known as (term) weights, have been developed. One of the best known schemes is tf-idf weighting (see the example below).
The definition of term depends on the application. Typically terms are single words, keywords, or longer phrases. If words are chosen to be the terms, the dimensionality of the vector is the number of words in the vocabulary (the number of distinct words occurring in the corpus).
Vector operations can be used to...
