from linear_regress.regression import fit, r_squared

# Verifica: RF-01, T-01
def test_fit_known_line():
    assert fit([1, 2, 3], [2, 4, 6]) == (2.0, 0.0)


def test_r_squared_perfect():
    # Verifica: RF-01, CA-01.2
    assert r_squared([1, 2, 3], [2, 4, 6], 2.0, 0.0) == 1.0
