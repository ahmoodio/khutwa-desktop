"""Embedded browser navigation and PDF lifecycle without requiring a display."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
import tempfile
import unittest

from embedded_browser import EmbeddedArchive,WebKit,is_pdf_response
from exam_resources import ResourceLibrary

ROOT=Path(__file__).resolve().parents[1]


class BrowserHelpersTests(unittest.TestCase):
    def test_pdf_mime_or_filename_is_supported(self):
        self.assertTrue(is_pdf_response('application/pdf; charset=binary'))
        self.assertTrue(is_pdf_response('application/octet-stream','EXAM.PDF'))
        self.assertFalse(is_pdf_response('text/html','download.php'))

    def test_browser_source_metadata_is_saved_with_local_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            library=ResourceLibrary(Path(folder),{'M'})
            record=library.import_pdf(ROOT/'assets/study-plan.pdf',subject='M',title='نموذج')
            library.set_source(record['id'],'https://home.moe.gov.om/paper.pdf','browser_download')
            saved=ResourceLibrary(Path(folder),{'M'}).records()[0]
            self.assertEqual(saved['origin'],'browser_download')
            self.assertEqual(saved['source_url'],'https://home.moe.gov.om/paper.pdf')
            self.assertFalse(saved['practiced'])


@unittest.skipIf(WebKit is None,'WebKitGTK 6 is not installed')
class BrowserLifecycleTests(unittest.TestCase):
    def test_inline_pdf_uses_viewer_and_is_not_forced_to_download(self):
        decision=Mock()
        decision.get_response.return_value.get_mime_type.return_value='application/pdf'
        decision.get_response.return_value.get_http_headers.return_value=None
        browser=SimpleNamespace(set_current_pdf=Mock())
        self.assertTrue(EmbeddedArchive.decide_policy(browser,None,decision,WebKit.PolicyDecisionType.RESPONSE))
        decision.use.assert_called_once()
        decision.download.assert_not_called()
        decision.reset_mock()
        decision.get_response.return_value.get_mime_type.return_value='text/html'
        self.assertFalse(EmbeddedArchive.decide_policy(browser,None,decision,WebKit.PolicyDecisionType.RESPONSE))
        decision.download.assert_not_called()

    def test_pdf_in_website_frame_is_rendered_even_with_attachment_header(self):
        decision=Mock()
        response=decision.get_response.return_value
        response.get_mime_type.return_value='application/pdf'
        response.get_uri.return_value='https://home.moe.gov.om/exam.pdf'
        response.get_http_headers.return_value.get_one.return_value='attachment; filename=exam.pdf'
        decision.is_main_frame_main_resource.return_value=False
        browser=SimpleNamespace(set_current_pdf=Mock())
        self.assertTrue(EmbeddedArchive.decide_policy(browser,None,decision,WebKit.PolicyDecisionType.RESPONSE))
        decision.use.assert_called_once();decision.download.assert_not_called()
        browser.set_current_pdf.assert_called_once_with('https://home.moe.gov.om/exam.pdf')

    def test_top_level_attachment_keeps_normal_download_behavior(self):
        decision=Mock()
        response=decision.get_response.return_value
        response.get_mime_type.return_value='application/pdf'
        response.get_http_headers.return_value.get_one.return_value='attachment; filename=exam.pdf'
        decision.is_main_frame_main_resource.return_value=True
        self.assertFalse(EmbeddedArchive.decide_policy(SimpleNamespace(set_current_pdf=Mock()),None,decision,WebKit.PolicyDecisionType.RESPONSE))
        decision.use.assert_not_called()

    def test_save_button_downloads_through_same_browser_session(self):
        browser=SimpleNamespace(view=Mock(),pdf_uri='https://home.moe.gov.om/exam.pdf')
        EmbeddedArchive.download_current_pdf(browser)
        browser.view.download_uri.assert_called_once_with(browser.pdf_uri)

    def test_installed_engine_exposes_pdfjs_viewer_feature(self):
        self.assertIsNotNone(WebKit.Settings.get_all_features().find('PDFJSViewer'))

    def test_new_window_link_stays_inside_the_app(self):
        decision=Mock()
        decision.get_navigation_action.return_value.get_request.return_value.get_uri.return_value='https://home.moe.gov.om/next'
        browser=SimpleNamespace(navigate_popup=Mock())
        with patch('embedded_browser.GLib.idle_add') as idle:
            self.assertTrue(EmbeddedArchive.decide_policy(browser,None,decision,WebKit.PolicyDecisionType.NEW_WINDOW_ACTION))
            idle.assert_called_once_with(browser.navigate_popup,'https://home.moe.gov.om/next')
        decision.ignore.assert_called_once()

    def test_pdf_destination_is_a_local_path_not_a_server_supplied_filename(self):
        with tempfile.TemporaryDirectory() as folder:
            download=Mock();download.get_response.return_value.get_mime_type.return_value='application/pdf'
            browser=SimpleNamespace(root=Path(folder),downloads={download:{'failed':False}},status=Mock(),window=Mock())
            self.assertTrue(EmbeddedArchive.download_destination(browser,download,'../../unsafe.pdf'))
            destination=Path(download.set_destination.call_args.args[0])
            self.assertEqual(destination.parent,Path(folder)/'downloads')
            self.assertEqual(destination.suffix,'.pdf')
            self.assertNotIn('unsafe',destination.name)
            self.assertFalse(str(destination).startswith('file:'))

    def test_finished_download_is_offered_to_library_only_after_success(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'paper.pdf';path.write_bytes((ROOT/'assets/study-plan.pdf').read_bytes())
            download=Mock();download.get_request.return_value.get_uri.return_value='https://home.moe.gov.om/paper.pdf'
            browser=SimpleNamespace(downloads={download:{'failed':False,'path':path,'name':'أسئلة.pdf'}},
                                    status=Mock(),on_pdf=Mock())
            EmbeddedArchive.download_finished(browser,download)
            browser.on_pdf.assert_called_once_with(str(path),'أسئلة.pdf','https://home.moe.gov.om/paper.pdf')
            self.assertFalse(browser.downloads)

    def test_failed_download_is_cleaned_without_importing(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'partial.pdf';path.write_bytes(b'%PDF-partial')
            download=Mock()
            browser=SimpleNamespace(downloads={download:{'failed':True,'path':path}},status=Mock(),on_pdf=Mock())
            EmbeddedArchive.download_finished(browser,download)
            self.assertFalse(path.exists());browser.on_pdf.assert_not_called()

    def test_engine_is_lazy_and_not_reloaded_when_switching_tabs(self):
        browser=SimpleNamespace(view=None,load=Mock())
        EmbeddedArchive.ensure_loaded(browser)
        browser.load.assert_called_once()
        browser.view=object()
        EmbeddedArchive.ensure_loaded(browser)
        browser.load.assert_called_once()
