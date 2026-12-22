import os
import time
import numpy as np
import pyopenms as oms

INPUT_FILE = "input.mzML"

# 1. Load reference experiment
ref_exp = oms.MSExperiment()
oms.MzMLFile().load(INPUT_FILE, ref_exp)


def make_options(zstd=False, zlib=False, mz_np=None, int_np=None, tol=0.0001):
    opts = oms.PeakFileOptions()
    opts.setZstdCompression(zstd)
    opts.setCompression(zlib)

    if mz_np is not None:
        cfg_mz = oms.NumpressConfig()
        cfg_mz.np_compression = mz_np
        cfg_mz.estimate_fixed_point = True
        cfg_mz.numpressErrorTolerance = tol
        opts.setNumpressConfigurationMassTime(cfg_mz)

    if int_np is not None:
        cfg_int = oms.NumpressConfig()
        cfg_int.np_compression = int_np
        cfg_int.estimate_fixed_point = True
        cfg_int.numpressErrorTolerance = tol
        opts.setNumpressConfigurationIntensity(cfg_int)

    return opts


configs = {
    "Uncompressed": make_options(),
    "Zlib only (lossless)": make_options(zlib=True),
    "Zstd only (lossless)": make_options(zstd=True),
    "Numpress (LINEAR+SLOF)": make_options(
        mz_np=oms.MSNumpressCoder.NumpressCompression.LINEAR,
        int_np=oms.MSNumpressCoder.NumpressCompression.SLOF,
    ),
    "Numpress + Zstd": make_options(
        zstd=True,
        mz_np=oms.MSNumpressCoder.NumpressCompression.LINEAR,
        int_np=oms.MSNumpressCoder.NumpressCompression.SLOF,
    ),
    "Numpress (LINEAR+PIC) + Zstd": make_options(
        zstd=True,
        mz_np=oms.MSNumpressCoder.NumpressCompression.LINEAR,
        int_np=oms.MSNumpressCoder.NumpressCompression.PIC,
    ),
}

# 2. Run benchmark across configurations
print(f"{'Mode':<30} | {'Size (MB)':>9} | {'Ratio':>6} | {'Write(s)':>8} | {'Max m/z err (Da)':>16} | {'Max Int Rel Err':>15}")
print("-" * 98)

base_size = None

for name, opts in configs.items():
    out_path = f"bench_{name.replace(' ', '_').replace('(', '').replace(')', '').replace('+', '_')}.mzML"

    # Write
    mzml = oms.MzMLFile()
    mzml.setOptions(opts)
    t0 = time.perf_counter()
    mzml.store(out_path, ref_exp)
    write_time = time.perf_counter() - t0

    size_mb = os.path.getsize(out_path) / (1024 * 1024)
    if base_size is None:
        base_size = size_mb
    ratio = base_size / size_mb

    # Reload to measure actual round-trip precision loss
    test_exp = oms.MSExperiment()
    oms.MzMLFile().load(out_path, test_exp)

    max_mz_err = 0.0
    max_int_rel_err = 0.0

    for s_ref, s_test in zip(ref_exp, test_exp):
        mz_ref, int_ref = s_ref.get_peaks()
        mz_test, int_test = s_test.get_peaks()

        if len(mz_ref) > 0:
            max_mz_err = max(max_mz_err, float(np.max(np.abs(mz_ref - mz_test))))

            nonzero = int_ref > 0
            if np.any(nonzero):
                rel_err = np.abs(int_ref[nonzero] - int_test[nonzero]) / int_ref[nonzero]
                max_int_rel_err = max(max_int_rel_err, float(np.max(rel_err)))

    print(f"{name:<30} | {size_mb:9.2f} | {ratio:5.2f}x | {write_time:8.2f} | {max_mz_err:16.2e} | {max_int_rel_err:15.2e}")
    os.remove(out_path)
