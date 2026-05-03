from mesh.bloom import BloomFilter


def test_bloom_basic():
    bf = BloomFilter(expected_items=10, false_positive_rate=0.001)
    items = [f"item{i}".encode() for i in range(10)]
    for it in items:
        bf.add(it)
    for it in items:
        assert it in bf
    # Check membership call for non-item (allowing false positive possibility)
    _ = (b"other" in bf)
