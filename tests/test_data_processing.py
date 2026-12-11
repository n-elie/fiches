"""
Tests pour app.utils.data_processing : fonctions pures testables sans UNIFI.
"""

import pytest
import numpy as np
import pyopenms as oms

from app.utils.data_processing import (
    RTRange,
    str_to_ionization_method,
    extract_trace_name,
    filter_centroid_peaks,
    downsample_profile,
    average_spectrum,
    centroid_experiment,
    load_mzml_spectra,
)


class TestRTRange:
    def test_init(self):
        rt = RTRange(low=1.0, high=2.0)
        assert rt.low == 1.0
        assert rt.high == 2.0

    def test_dataclass_fields(self):
        rt = RTRange(1.0, 2.0)
        assert rt.low == 1.0 and rt.high == 2.0


class TestStrToIonizationMethod:
    def test_esi(self):
        assert str_to_ionization_method('ESI') == oms.IonSource.IonizationMethod.ESI

    def test_case_insensitive(self):
        assert str_to_ionization_method('esi') == oms.IonSource.IonizationMethod.ESI

    def test_unknown_returns_null(self):
        assert str_to_ionization_method('NOTAMETHOD') == oms.IonSource.IonizationMethod.IONMETHODNULL

    def test_empty_string(self):
        assert str_to_ionization_method('') == oms.IonSource.IonizationMethod.IONMETHODNULL


class TestExtractTraceName:
    def test_returns_string(self):
        result = extract_trace_name('Function 1')
        assert isinstance(result, str)

    def test_with_prefix(self):
        result = extract_trace_name('MS Function 1')
        assert isinstance(result, str)


class TestFilterCentroidPeaks:
    def _make_spectrum(self, mzs, intensities):
        spec = oms.MSSpectrum()
        spec.set_peaks((np.array(mzs, dtype=np.float64), np.array(intensities, dtype=np.float64)))
        return spec

    def test_returns_spectrum(self):
        spec = self._make_spectrum([100.0, 200.0], [1e6, 1e6])
        result = filter_centroid_peaks(spec, abs_threshold=1e3, rel_threshold=0.01)
        assert result is not None
        mzs, _ = result.get_peaks()
        assert len(mzs) >= 0  # ne plante pas

    def test_empty_spectrum(self):
        spec = self._make_spectrum([], [])
        result = filter_centroid_peaks(spec)
        mzs, _ = result.get_peaks()
        assert len(mzs) == 0


class TestDownsampleProfile:
    def test_downsample_large(self):
        mzs = np.linspace(100, 200, 10000)
        intens = np.sin(mzs)
        spec = oms.MSSpectrum()
        spec.set_peaks((mzs, intens))
        result = downsample_profile(spec, max_points=100)
        mzs_out, _ = result.get_peaks()
        assert len(mzs_out) <= 100

    def test_small_spectrum_unchanged(self):
        mzs = np.array([100.0, 101.0, 102.0])
        intens = np.array([1.0, 2.0, 3.0])
        spec = oms.MSSpectrum()
        spec.set_peaks((mzs, intens))
        result = downsample_profile(spec, max_points=1000)
        mzs_out, _ = result.get_peaks()
        assert len(mzs_out) == 3


class TestAverageSpectrum:
    def test_average_with_spectra(self):
        exp = oms.MSExperiment()
        for i in range(3):
            spec = oms.MSSpectrum()
            spec.set_peaks((np.array([100.0 + i]), np.array([1000.0])))
            spec.setRT(i * 0.1 + 0.1)
            spec.setMSLevel(1)
            exp.addSpectrum(spec)
        result = average_spectrum(exp, RTRange(0.0, 0.5))
        mzs, intens = result.get_peaks()
        assert len(mzs) >= 1


class TestCentroidExperiment:
    def test_centroid_with_spectrum(self):
        exp = oms.MSExperiment()
        spec = oms.MSSpectrum()
        spec.set_peaks((np.array([100.0, 100.01, 100.02]), np.array([100.0, 1000.0, 100.0])))
        spec.setMSLevel(1)
        exp.addSpectrum(spec)
        result = centroid_experiment(exp)
        assert result is not None


class TestLoadMzmlSpectra:
    def test_nonexistent_raises(self):
        with pytest.raises(Exception):
            load_mzml_spectra('/nonexistent.mzML')

    def test_invalid_content_raises(self, tmp_path):
        f = tmp_path / 'bad.mzML'
        f.write_text('garbage')
        with pytest.raises(Exception):
            load_mzml_spectra(str(f))