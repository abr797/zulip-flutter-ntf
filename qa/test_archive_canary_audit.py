"""Synthetic archives only: tests known-canary gate, not actual APK safety."""
import base64
from pathlib import Path
import tempfile
import unittest
import warnings
import zipfile

from archive_canary_audit import audit_known_canaries, ArchiveAuditBlocked


KEY=b'fictional-p12-byte-model'
PASSWORD='fictional-password-model'
ROOTS=('/workspace/synthetic-build-model',)
BASE={'AndroidManifest.xml':b'fake manifest','resources.arsc':b'fake resources',
      'classes.dex':b'fake dex','assets/flutter_assets/a':b'fake asset'}


class ArchiveCanaryModels(unittest.TestCase):
    def audit(self, entries, *, comment=b'', duplicate=None):
        with tempfile.TemporaryDirectory() as root:
            apk=Path(root)/'sample.apk'
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', UserWarning)
                with zipfile.ZipFile(apk,'w',compression=zipfile.ZIP_DEFLATED) as out:
                    for name,data in entries.items():out.writestr(name,data)
                    if duplicate:out.writestr(duplicate,b'duplicate')
                    out.comment=comment
            return audit_known_canaries(apk,KEY,PASSWORD,ROOTS,chunk_size=31)

    def test_scans_every_decompressed_entry_and_raw_archive(self):
        value=self.audit(BASE)
        self.assertEqual(value['entries'],len(BASE))
        self.assertEqual(value['decompressed_bytes'],sum(map(len,BASE.values())))
        self.assertEqual(value['scope'],'known-canaries-only')
        for path in BASE:
            for value in (KEY,base64.b64encode(KEY),PASSWORD.encode(),base64.b64encode(PASSWORD.encode()).decode().encode('utf-32be'),'qa-first@example.invalid'.encode('utf-16be'),
                          'qa-login-only'.encode('utf-32le'),ROOTS[0].encode('utf-16le'),
                          b'-----BEGIN PRIVATE KEY-----'):
                with self.subTest(path=path,kind=len(value)),self.assertRaises(ArchiveAuditBlocked):
                    self.audit({**BASE,path:b'x'*29+value+b'end'})
        with self.assertRaises(ArchiveAuditBlocked):self.audit(BASE,comment=PASSWORD.encode())

    def test_archive_structure_and_sensitive_names_fail_closed(self):
        for name in ('../escape','/absolute','assets\\bad','assets/demo.p12',
                     'assets/managed-fixture.json','assets/keys/server.key'):
            with self.subTest(name=name),self.assertRaises(ArchiveAuditBlocked):
                self.audit({**BASE,name:b'model'})
        with self.assertRaises(ArchiveAuditBlocked):self.audit(BASE,duplicate='classes.dex')
        with self.assertRaises(ArchiveAuditBlocked):self.audit({'AndroidManifest.xml':b'only'})

    def test_bad_zip_and_symlink_are_not_accepted(self):
        with tempfile.TemporaryDirectory() as root:
            file=Path(root)/'sample.apk'
            file.write_bytes(b'not a zip')
            with self.assertRaises(ArchiveAuditBlocked):audit_known_canaries(file,KEY,PASSWORD,ROOTS)
            link=Path(root)/'link.apk'
            link.symlink_to(file)
            with self.assertRaises(ArchiveAuditBlocked):audit_known_canaries(link,KEY,PASSWORD,ROOTS)

    def test_deflate_declared_prefix_cannot_hide_actual_output(self):
        import struct
        import zlib
        with tempfile.TemporaryDirectory() as root:
            file=Path(root)/'sample.apk'
            with zipfile.ZipFile(file,'w',compression=zipfile.ZIP_DEFLATED) as out:
                for name,payload in {**BASE,'classes.dex':b'good'+PASSWORD.encode()}.items():
                    out.writestr(name,payload)
            with zipfile.ZipFile(file) as archive:
                local=archive.getinfo('classes.dex').header_offset
                central=archive.start_dir
            value=bytearray(file.read_bytes())
            # Central records: 46 fixed bytes, then name, extra, comment.
            while value[central:central+4]==b'PK\x01\x02':
                n,e,c=struct.unpack_from('<HHH',value,central+28)
                if value[central+46:central+46+n]==b'classes.dex':break
                central+=46+n+e+c
            crc=zlib.crc32(b'good')
            struct.pack_into('<I',value,local+14,crc)
            struct.pack_into('<I',value,local+22,4)
            struct.pack_into('<I',value,central+16,crc)
            struct.pack_into('<I',value,central+24,4)
            file.write_bytes(value)
            with zipfile.ZipFile(file) as archive:
                self.assertEqual(archive.read('classes.dex'),b'good') # observed false-negative seam
                self.assertIsNone(archive.testzip())
            with self.assertRaises(ArchiveAuditBlocked):audit_known_canaries(file,KEY,PASSWORD,ROOTS)

    def test_generator_build_roots_remain_in_exact_needle_set(self):
        from archive_canary_audit import needles_for
        self.assertTrue(ROOTS[0].encode() in needles_for(KEY,PASSWORD,(p for p in ROOTS)))
        with self.assertRaises(ArchiveAuditBlocked):needles_for(KEY,PASSWORD,iter(()))

    def test_all_known_fixture_fragments_including_standalone_channel(self):
        for canary in ('qa-channel','qa-topic','qa-projects','qa-unconfigured','qa-zz-','qa-sounds','QA channel','wrong.invalid'):
            with self.assertRaises(ArchiveAuditBlocked):self.audit({**BASE,'classes.dex':canary.encode()})

    def test_directory_local_header_and_central_count_must_agree(self):
        import struct
        with tempfile.TemporaryDirectory() as root:
            file=Path(root)/'sample.apk'
            with zipfile.ZipFile(file,'w',compression=zipfile.ZIP_DEFLATED) as out:
                for name,data in {**BASE,'assets/empty/':b''}.items():out.writestr(name,data)
            pristine=file.read_bytes()
            with zipfile.ZipFile(file) as archive:local=archive.getinfo('assets/empty/').header_offset
            corrupt=bytearray(pristine)
            corrupt[local+30:local+30+len('assets/empty/')]=b'assets/wrong/'
            file.write_bytes(corrupt)
            with self.assertRaises(ArchiveAuditBlocked):audit_known_canaries(file,KEY,PASSWORD,ROOTS)
            corrupt=bytearray(pristine)
            eocd=corrupt.rfind(b'PK\x05\x06')
            struct.pack_into('<HH',corrupt,eocd+8,65535,65535)
            file.write_bytes(corrupt)
            with self.assertRaises(ArchiveAuditBlocked):audit_known_canaries(file,KEY,PASSWORD,ROOTS)

    def test_valid_descriptor_and_synthetic_apk_signing_envelope(self):
        import io
        import struct
        class NonSeekable(io.BytesIO):
            def seek(self,*_):raise OSError('nonseekable')
        stream=NonSeekable()
        with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED) as out:
            for name,data in BASE.items():out.writestr(name,data)
        with tempfile.TemporaryDirectory() as root:
            file=Path(root)/'sample.apk'
            file.write_bytes(stream.getvalue())
            self.assertEqual(audit_known_canaries(file,KEY,PASSWORD,ROOTS)['entries'],len(BASE))
            # Envelope shape only: not a real cryptographic signature.
            data=bytearray(file.read_bytes())
            with zipfile.ZipFile(file) as archive:cd=archive.start_dir
            fake_block=struct.pack('<QQ16s',24,24,b'APK Sig Block 42')
            data[cd:cd]=fake_block
            end=data.rfind(b'PK\x05\x06')
            struct.pack_into('<I',data,end+16,cd+len(fake_block))
            file.write_bytes(data)
            self.assertEqual(audit_known_canaries(file,KEY,PASSWORD,ROOTS)['entries'],len(BASE))

    def test_preallocation_rejects_underreported_count_alternate_eocd_and_zip64(self):
        import struct
        with tempfile.TemporaryDirectory() as root:
            file=Path(root)/'sample.apk'
            with zipfile.ZipFile(file,'w') as out:
                for name,data in BASE.items():out.writestr(name,data)
            pristine=file.read_bytes();end=pristine.rfind(b'PK\x05\x06')
            for kind in ('small-count','eocd-in-comment','zip64-locator'):
                data=bytearray(pristine)
                if kind=='small-count':
                    struct.pack_into('<HH',data,end+8,1,1)
                elif kind=='eocd-in-comment':
                    data.extend(b'commentPK\x05\x06')
                    struct.pack_into('<H',data,end+20,len(data)-end-22)
                else:
                    # Put forbidden locator magic exactly before EOCD.
                    data[end-20:end-16]=b'PK\x06\x07'
                file.write_bytes(data)
                with self.assertRaises(ArchiveAuditBlocked):audit_known_canaries(file,KEY,PASSWORD,ROOTS)


if __name__=='__main__':unittest.main()
