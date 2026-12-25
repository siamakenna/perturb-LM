"""Run a single-threaded local sensitivity analysis."""

import os


def run():
    for name in (
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "MKL_NUM_THREADS",
        "BLIS_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    ):
        os.environ[name] = "1"

    from sensitivity_core import main

    main()


if __name__ == "__main__":
    run()
