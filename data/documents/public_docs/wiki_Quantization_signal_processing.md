# Quantization (signal processing)

- **Source Type**: Public Technical Documentation (Wikipedia)
- **Topic**: Quantization (signal processing)
- **URL**: https://en.wikipedia.org/wiki/Quantization_(signal_processing)

## Overview

In mathematics and digital signal processing, quantization is the process of mapping input values from a large set (often a continuous set) to output values in a (countable) smaller set, often with a finite number of elements.  Rounding and truncation are typical examples of quantization processes.  Quantization is involved to some degree in nearly all digital signal processing, as the process of representing a signal in digital form ordinarily involves rounding.  Quantization also forms the core of essentially all lossy compression algorithms.
The difference between an input value and its quantized value (such as round-off error) is referred to as quantization error, noise or distortion.  A device or algorithmic function that performs quantization is called a quantizer.  An analog-to-digital converter is an example of a quantizer.


== Example ==

For example, rounding a real number x to the nearest integer value forms a very basic type of quantizer – a uniform one.  A typical (mid-tread) uniform quantizer with a quantization step size equal to some value Δ can be expressed as

Q(x)=Δ⋅⌊xΔ+12⌋,
where the notation ⌊ ⌋ denotes the floor function.
Alternatively, the same quantizer may be...
