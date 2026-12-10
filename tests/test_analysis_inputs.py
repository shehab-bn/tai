import io
import zipfile

import pytest

from tosai.orchestrator import analysis_inputs, workspace_runner
from tosai.orchestrator.workspace_process import Limits


def workbook(sheet="<worksheet><row r='1'><c r='A1'/></row></worksheet>", **extra):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
        for path, value in extra.items():
            archive.writestr(path, value)
    return output.getvalue()


def spreadsheet():
    sheet_ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    package_ns = "http://schemas.openxmlformats.org/package/2006"
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        archive.writestr("[Content_Types].xml", f'<Types xmlns="{package_ns}/content-types">'
                         '<Override PartName="/xl/workbook.xml" '
                         'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                         '</Types>')
        archive.writestr("xl/workbook.xml", f'<workbook xmlns="{sheet_ns}" xmlns:r="{rel_ns}">'
                         '<sheets><sheet name="Sample" sheetId="1" r:id="rId1"/></sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{package_ns}/relationships">'
                         f'<Relationship Id="rId1" Type="{rel_ns}/worksheet" Target="worksheets/sheet1.xml"/>'
                         '</Relationships>')
        archive.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{sheet_ns}"><sheetData>'
                         '<row r="1"><c r="A1" t="inlineStr"><is><t>amount</t></is></c></row>'
                         '<row r="2"><c r="A2"><v>2</v></c></row><row r="3"><c r="A3"><v>3</v></c></row>'
                         '</sheetData></worksheet>')
    return result.getvalue()


def test_dataset_limits(monkeypatch):
    monkeypatch.setattr(analysis_inputs, "MAX_COLUMNS", 1)
    assert analysis_inputs.validate_dataset("data.csv", b"name\nvalue\n") == ".csv"
    assert analysis_inputs.validate_dataset("data.xlsx", workbook()) == ".xlsx"
    with pytest.raises(ValueError, match="row or column"):
        analysis_inputs.validate_dataset("data.csv", b"one,two\n")
    with pytest.raises(ValueError, match="row or column"):
        analysis_inputs.validate_dataset("data.xlsx", workbook("<worksheet><c r='B1'/></worksheet>"))


@pytest.mark.parametrize("raw", [
    workbook(**{"xl/vbaProject.bin": "macro"}),
    workbook(**{"xl/externalLinks/externalLink1.xml": "<externalLink/>"}),
    workbook(**{"xl/_rels/workbook.xml.rels": "<Relationship TargetMode='External'/>"}),
    workbook(**{"xl/_rels/workbook.xml.rels": "<Relationship Target='https://example.invalid/sheet'/>"}),
    workbook("<worksheet><c r='A1'><f>1+1</f></c></worksheet>"),
    workbook("<!DOCTYPE sheet><worksheet/>"),
    workbook(**{"../unsafe.xml": "<sheet/>"}),
])
def test_unsafe_workbooks_refused(raw):
    with pytest.raises(ValueError):
        analysis_inputs.validate_dataset("data.xlsx", raw)


def test_cloud_analysis_fails_before_docker(monkeypatch):
    monkeypatch.setenv("TOSAI_CLOUD", "1")

    def unexpected(**kwargs):
        pytest.fail("Cloud analysis checked Docker")

    monkeypatch.setattr(workspace_runner, "configuration", unexpected)
    assert workspace_runner.execute(
        {}, 1024, ("python", "-c", "print(1)"),
        org_id=1, org_limit=1, analysis_limits=Limits(64, "1", 32, 1),
    ) == {"error": "Data analysis is unavailable in Cloud."}
