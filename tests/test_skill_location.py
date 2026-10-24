import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('spotgrid_installer_location',ROOT/'scripts'/'install_agent_access.py')
installer=importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class SkillLocationTests(unittest.TestCase):
    def test_location_can_be_added_to_existing_skills_without_overwriting_user_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder);home=base/'home';project=base/'project';recorded={}
            (project/'agent-access').mkdir(parents=True)
            for name in installer.SKILLS:
                source=project/'skills'/name;source.mkdir(parents=True)
                (source/'SKILL.md').write_text('Original skill')
                target=home/'.agents'/'skills'/name
                shutil.copytree(source,target)
                recorded[str(target/'SKILL.md')]=hashlib.sha256((target/'SKILL.md').read_bytes()).hexdigest()
            (project/'agent-access'/'installed-skills.json').write_text(json.dumps(recorded))
            with patch.object(installer,'ROOT',project),patch.object(installer.Path,'home',return_value=home):
                installer.install_skills()
                target=home/'.agents'/'skills'/'spotgrid-research'
                self.assertTrue((target/'references'/'local-service.json').is_file())
                (target/'SKILL.md').write_text('User edited skill')
                (project/'skills'/'spotgrid-research'/'SKILL.md').write_text('New upstream skill')
                with self.assertRaisesRegex(RuntimeError,'Preserve user edits'):installer.install_skills()
                self.assertEqual((target/'SKILL.md').read_text(),'User edited skill')

    def test_installed_location_is_refreshed_after_project_move(self):
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder);home=base/'home';original=base/'original';moved=base/'moved'
            (original/'agent-access').mkdir(parents=True)
            for name in installer.SKILLS:
                source=original/'skills'/name;source.mkdir(parents=True)
                (source/'SKILL.md').write_text('---\nname: '+name+'\ndescription: test\n---\nTest skill.\n')
            with patch.object(installer,'ROOT',original),patch.object(installer.Path,'home',return_value=home):
                installer.install_skills()
            path=home/'.agents'/'skills'/'spotgrid-research'/'references'/'local-service.json'
            self.assertTrue(path.is_file(),'No offline-readable service location was installed')
            self.assertEqual(json.loads(path.read_text())['workspace'],str(original))
            shutil.copytree(original,moved)
            with patch.object(installer,'ROOT',moved),patch.object(installer.Path,'home',return_value=home):
                installer.install_skills()
            for name in installer.SKILLS:
                path=home/'.agents'/'skills'/name/'references'/'local-service.json'
                data=json.loads(path.read_text())
                self.assertEqual(data['workspace'],str(moved))
                self.assertEqual(data['launchers']['powershell'],str(moved/'Start-SpotGrid.ps1'))
                self.assertEqual(data['url'],'http://127.0.0.1:8766')
            manifest=json.loads((moved/'agent-access'/'installed-skills.json').read_text())
            self.assertEqual(manifest[str(path)],hashlib.sha256(path.read_bytes()).hexdigest())


if __name__=='__main__':unittest.main()
