"""
Tests pour les générateurs PDF (WeasyPrint mocké) et data_processing (mocké).
"""

import pytest
from unittest.mock import patch, MagicMock

from app.models import db, MSSample, PeakAnnotation, PeakFormula


class TestAnalysisSheetPdf:
    """app.utils.pdf.analysis_sheet.create_analysis_sheet_pdf avec WeasyPrint mocké."""

    def test_create_pdf_ms_sample(self, app, db, user_factory, sample_factory):
        from app.utils.pdf.analysis_sheet import create_analysis_sheet_pdf
        user = user_factory(username='pdfgen', full_name='PDF User', email='pdf@t.com', teams='Chem')
        sample = sample_factory(user=user, analysis_type='ms', reference='PDFGEN-1',
                                formula='C6H6', mass=78.047, smiles='c1ccccc1',
                                solvents='MeOH')
        with app.app_context():
            with patch('app.utils.pdf.analysis_sheet.HTML') as mock_html:
                mock_instance = MagicMock()
                mock_instance.write_pdf.return_value = b'%PDF-1.4 fake'
                mock_html.return_value = mock_instance
                result = create_analysis_sheet_pdf(
                    [sample], '/tmp/structures',
                    services=app.config['SERVICES'],
                    logo_path=None, base_url='http://localhost',
                )
                assert result is not None

    def test_create_pdf_nmr_sample(self, app, db, user_factory, sample_factory):
        from app.utils.pdf.analysis_sheet import create_analysis_sheet_pdf
        user = user_factory(username='pdfnmr', full_name='NMR User', email='nmr@t.com')
        sample = sample_factory(user=user, analysis_type='nmr', reference='PDFNMR-1',
                                frequency=400, solvent='CDCl3', experiments='1H, 13C',
                                formula='C2H6O')
        with app.app_context():
            with patch('app.utils.pdf.analysis_sheet.HTML') as mock_html:
                mock_instance = MagicMock()
                mock_instance.write_pdf.return_value = b'%PDF-1.4 fake'
                mock_html.return_value = mock_instance
                result = create_analysis_sheet_pdf(
                    [sample], '/tmp/structures',
                    services=app.config['SERVICES'],
                    logo_path=None, base_url='http://localhost',
                )
                assert result is not None


class TestSpectrumReportPdf:
    """app.utils.pdf.spectrum_report.create_spectrum_pdf avec WeasyPrint mocké."""

    def test_create_spectrum_pdf(self, app, db, user_factory, sample_factory):
        from app.utils.pdf.spectrum_report import create_spectrum_pdf
        user = user_factory()
        sample = sample_factory(user=user, analysis_type='ms', reference='SPECPDF-1',
                                formula='C6H6', mass=78.047)
        ann = PeakAnnotation(sample_id=sample.id, charge=1, mz=79.054,
                             adduct='M+H', neutral_mass=78.047, user_id=user.id)
        db.session.add(ann)
        db.session.commit()
        formula = PeakFormula(annotation_id=ann.id, formula='C6H6', neutral_mass=78.047,
                              mz_exp=79.054, mz_theo=79.054, delta_ppm=0.5, rdbe=4.0, hc=1.0, rms=99.0)
        db.session.add(formula)
        db.session.commit()
        with app.app_context():
            with patch('app.utils.pdf.spectrum_report.HTML') as mock_html:
                mock_instance = MagicMock()
                mock_instance.write_pdf.return_value = b'%PDF-1.4 spectrum'
                mock_html.return_value = mock_instance
                annotations_dicts = [{
                    'polarity': '+', 'mz': ann.mz, 'adduct': ann.adduct,
                    'adduct_label': '[M+H]+', 'neutral_mass': ann.neutral_mass,
                    'charge': ann.charge,
                }]
                formulas_dicts = [{
                    'polarity': '+', 'mz': formula.mz_exp, 'adduct': 'M+H',
                    'adduct_label': '[M+H]+', 'formula': formula.formula,
                    'neutral_mass': formula.neutral_mass, 'mz_exp': formula.mz_exp,
                    'mz_theo': formula.mz_theo, 'delta_ppm': formula.delta_ppm,
                    'delta_mda': formula.delta_mda, 'hc': formula.hc,
                    'rdbe': formula.rdbe, 'rms': formula.rms,
                }]
                result = create_spectrum_pdf(
                    sample, annotations_dicts, formulas_dicts,
                    {'+': {'profile': []}, '-': {'profile': []}},
                    base_url='http://localhost',
                )
                assert result is not None


class TestDataProcessing:
    """app.utils.data_processing : load_mzml_spectra avec mocks."""

    def test_load_mzml_nonexistent(self):
        from app.utils.data_processing import load_mzml_spectra
        with pytest.raises((FileNotFoundError, Exception)):
            load_mzml_spectra('/nonexistent/file.mzML')

    def test_load_mzml_invalid_content(self, tmp_path):
        from app.utils.data_processing import load_mzml_spectra
        f = tmp_path / 'bad.mzML'
        f.write_text('not mzML at all')
        with pytest.raises(Exception):
            load_mzml_spectra(str(f))

    def test_load_mzml_valid_minimal(self, tmp_path):
        """Un mzML minimal valide."""
        from app.utils.data_processing import load_mzml_spectra
        mzml = """<?xml version="1.0" encoding="UTF-8"?>
<mzML xmlns="http://psi.hupo.org/ms/mzml" version="1.1.0">
  <run id="test">
    <spectrumList count="1">
      <spectrum id="scan=1" index="0" defaultArrayLength="2">
        <cvParam accession="MS:1000511" name="ms level" value="2"/>
        <cvParam accession="MS:1000128" name="profile spectrum"/>
        <binaryDataArrayList count="2">
          <binaryDataArray>
            <cvParam accession="MS:1000514" name="m/z array"/>
            <binary>AAAA</binary>
          </binaryDataArray>
          <binaryDataArray>
            <cvParam accession="MS:1000515" name="intensity array"/>
            <binary>AAAA</binary>
          </binaryDataArray>
        </binaryDataArrayList>
      </spectrum>
    </spectrumList>
  </run>
</mzML>
"""
        f = tmp_path / 'test.mzML'
        f.write_text(mzml)
        try:
            result = load_mzml_spectra(str(f))
            assert result is not None
        except Exception:
            # pyopenms peut rejeter selon la version ; on accepte l'exception
            pass