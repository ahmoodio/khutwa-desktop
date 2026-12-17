"""HTTP request and discovery behavior using controlled responses, not a live site."""
from email.message import Message
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from archive_fetch import ArchiveClient, ArchiveParser, FetchError
from exam_resources import ARCHIVE_URL, ResourceLibrary

ROOT=Path(__file__).resolve().parents[1]
HTML='''<!doctype html><html><head><title>زاويتي · اختبارات</title></head><body>
<script>fetch('invented.pdf')</script>
<h1>نماذج الفصل الأول</h1><table><tr><td>الرياضيات المتقدمة</td><td>
<a href="/uploads/math-paper.pdf">تحميل الأسئلة</a>
<a href="download.php?id=7&amp;type=answer">نموذج إجابة</a></td></tr></table>
<a href="/uploads/math-paper.pdf">نسخة مكررة</a>
<a href="javascript:alert(1)">غير صالح</a><a href="file:///etc/passwd">غير صالح</a>
<a href="details.php?id=10">تفاصيل</a><a download href="/download/12">ملف</a>
<a href="#" onclick="window.open('/files/writing.pdf','_blank')">كتابة</a>
<iframe src="/files/embedded.pdf" title="ورقة مضمّنة"></iframe>
</body></html>'''


class Response(BytesIO):
    def __init__(self,body,url=ARCHIVE_URL,content_type='text/html; charset=utf-8'):
        super().__init__(body)
        self.url=url;self.headers=Message();self.headers['Content-Type']=content_type

    def geturl(self):return self.url


class ArchiveFetchTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name)

    def client(self,body=HTML,url=ARCHIVE_URL,content_type='text/html; charset=utf-8'):
        body=body.encode() if isinstance(body,str) else body
        return ArchiveClient(self.root/'cache',opener=lambda request,timeout:Response(body,url,content_type))

    def test_fetch_preserves_filtered_url_and_discovers_real_links_and_row_context(self):
        requests=[]
        def opener(request,timeout):
            requests.append((request.full_url,timeout))
            return Response(HTML.encode())
        data=ArchiveClient(self.root/'cache',opener).fetch()
        self.assertEqual(requests,[(ARCHIVE_URL,25)])
        self.assertEqual(data['title'],'زاويتي · اختبارات')
        pdf=next(link for link in data['links'] if link['url'].endswith('math-paper.pdf'))
        self.assertTrue(pdf['is_pdf']);self.assertTrue(pdf['download_hint'])
        self.assertIn('الرياضيات المتقدمة',pdf['context'])
        self.assertEqual(sum(link['url'].endswith('math-paper.pdf') for link in data['links']),1)
        self.assertTrue(any(link['url'].endswith('writing.pdf') for link in data['links']))
        self.assertTrue(any(link['url'].endswith('embedded.pdf') for link in data['links']))
        self.assertFalse(any('invented.pdf' in link['url'] or link['url'].startswith('file:') for link in data['links']))
        self.assertNotIn('fetch(',data['text'])

    def test_download_routes_are_kept_without_guessing_a_pdf_url(self):
        data=self.client().fetch()
        route=next(link for link in data['links'] if 'download.php' in link['url'])
        self.assertEqual(route['url'],'https://home.moe.gov.om/download.php?id=7&type=answer')
        self.assertTrue(route['download_hint']);self.assertFalse(route['is_pdf'])
        attribute=next(link for link in data['links'] if link['url'].endswith('/download/12'))
        self.assertTrue(attribute['download_hint'])

    def test_relative_links_follow_final_redirect_and_html_base(self):
        data=self.client('<base href="/papers/"><a href="sample.pdf">PDF</a>',url='https://home.moe.gov.om/redirect/view').fetch()
        self.assertEqual(data['links'][0]['url'],'https://home.moe.gov.om/papers/sample.pdf')
        self.assertEqual(data['final_url'],'https://home.moe.gov.om/redirect/view')

    def test_arabic_legacy_encoding_is_decoded(self):
        html='<meta charset="windows-1256"><title>نماذج الرياضيات</title><p>أسئلة</p>'
        data=self.client(html.encode('cp1256'),content_type='text/html').fetch()
        self.assertEqual(data['title'],'نماذج الرياضيات')
        self.assertIn('أسئلة',data['text'])

    def test_arabic_download_paths_are_encoded_for_http(self):
        requests=[]
        def opener(request,timeout):
            requests.append(request.full_url)
            return Response('<p>صفحة</p>'.encode())
        ArchiveClient(self.root/'cache',opener).fetch('https://home.moe.gov.om/اختبار عربي.php?name=عربي')
        self.assertNotIn(' ',requests[0])
        self.assertTrue(requests[0].isascii())
        self.assertIn('%D8',requests[0])

    def test_malformed_individual_link_does_not_break_page_fetch(self):
        data=self.client('<p>نماذج</p><a href="http://[">تالف</a><a href="ok.pdf">ورقة</a>').fetch()
        self.assertEqual(len(data['links']),1)
        self.assertTrue(data['links'][0]['url'].endswith('ok.pdf'))

    def test_cached_page_survives_network_failure(self):
        client=self.client();fresh=client.fetch()
        def offline(*args,**kwargs):raise URLError('network unavailable')
        client.opener=offline
        with self.assertRaises(FetchError):client.fetch()
        self.assertEqual(client.cached(),fresh)
        self.assertEqual(ArchiveClient(self.root/'cache').cached(),fresh)

    def test_http_failure_and_browser_challenge_do_not_replace_cache(self):
        client=self.client();fresh=client.fetch()
        def forbidden(*args,**kwargs):raise HTTPError(ARCHIVE_URL,403,'Forbidden',None,None)
        client.opener=forbidden
        with self.assertRaisesRegex(FetchError,'403'):client.fetch()
        challenge=self.client('<title>Just a moment...</title><p>Check your browser</p>')
        with self.assertRaisesRegex(FetchError,'المتصفح'):challenge.fetch()
        self.assertEqual(client.cached(),fresh)

    def test_page_with_no_document_links_still_has_readable_content(self):
        data=self.client('<title>زاويتي</title><p>اختر المادة لعرض الملفات</p>').fetch()
        self.assertFalse(data['links'])
        self.assertIn('اختر المادة',data['text'])

    def test_empty_and_oversized_pages_fail(self):
        with self.assertRaises(FetchError):self.client('').fetch()
        with patch('archive_fetch.MAX_PAGE_BYTES',10):
            with self.assertRaises(FetchError):self.client().fetch()

    def test_pdf_download_enters_library_and_is_available_offline(self):
        pdf=(ROOT/'assets/study-plan.pdf').read_bytes()
        client=self.client(pdf,url='https://home.moe.gov.om/files/paper.pdf',content_type='application/pdf')
        library=ResourceLibrary(self.root/'library',{'M'})
        record=client.download('https://home.moe.gov.om/download.php?id=1',library,subject='M',title='ورقة تدريب')
        self.assertEqual(library.path_for(record['id']).read_bytes(),pdf)
        self.assertEqual(record['origin'],'archive_download')
        self.assertEqual(record['source_url'],'https://home.moe.gov.om/files/paper.pdf')
        self.assertEqual(library.records()[0]['title'],'ورقة تدريب')
        self.assertFalse(list(library.root.glob('.download-*')))

    def test_html_download_response_is_not_imported_as_pdf(self):
        library=ResourceLibrary(self.root/'library',{'M'})
        with self.assertRaisesRegex(FetchError,'جلب الرابط'):
            self.client().download(ARCHIVE_URL,library,subject='M')
        self.assertFalse(library.records())
        self.assertFalse(list(library.root.glob('.download-*')))

    def test_bad_cache_and_non_web_schemes_are_rejected(self):
        client=self.client();client.fetch()
        client.cache_path(ARCHIVE_URL).write_text('{broken')
        self.assertIsNone(client.cached())
        with self.assertRaises(FetchError):client.fetch('file:///etc/passwd')
