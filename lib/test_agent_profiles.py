import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import agent_profiles as p

class Profiles(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name);self.home=self.base/'home';self.home.mkdir()
        self.env=patch.dict(os.environ,{'HOME':str(self.home),'USERPROFILE':str(self.home),'PERSONAL_CODE_DIR':str(self.home/'personal code')})
        self.env.start();self.addCleanup(self.env.stop)
        for k in ('AGENT_MACHINE','CLAUDE_CODE_REMOTE'): os.environ.pop(k,None)
        (self.home/'personal code').mkdir()
    def repo(self,owner='jnelken'):
        r=self.base/('repo '+owner);r.mkdir();subprocess.run(['git','init','-q',str(r)],check=True)
        subprocess.run(['git','-C',str(r),'remote','add','origin',f'git@github.com:{owner}/example.git'],check=True)
        return r
    def test_brief_points_to_complete_profile_and_keeps_text_mode(self):
        repo = self.repo('Concentro-Inc')
        env = dict(os.environ, AGENT_MACHINE='work-mac',
                   AGENT_PROFILE_CONFIG=str(self.base / 'absent.json'))
        command = [str(p.ROOT / 'bin/agent-profile'), 'resolve', '--harness', 'claude',
                   '--target', str(repo)]
        brief = subprocess.check_output([*command, '--brief'], env=env, text=True)
        full = subprocess.check_output([*command, '--text'], env=env, text=True)
        path = self.home / '.cache/agent-profiles/development-work-work-mac-claude.md'
        self.assertEqual(path.read_text(encoding='utf-8') + '\n', full)
        self.assertTrue(len(brief.splitlines()) < 40)
        line_count = len(path.read_text(encoding='utf-8').splitlines())
        self.assertIn(f'File: {path} ({line_count} lines)', brief)
        self.assertIn('Read this file in full', brief)
        self.assertIn('machine/work-mac.md', brief)
        self.assertIn('Offload agent work to jake2', full)
        self.assertNotIn('Offload agent work to jake2', brief)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        path.write_text('obsolete')
        subprocess.check_output([*command, '--brief'], env=env, text=True)
        self.assertEqual(path.read_text(encoding='utf-8') + '\n', full)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_code_root(self):
        root=self.home/'code';root.mkdir()
        self.assertEqual(p.classify(root,{})[0],'work')
        self.assertEqual(p.classify(self.home/'personal code',{})[0],'personal')
    def test_repository_ownership_beats_machine(self):
        r=self.repo();self.assertEqual(p.classify(r,{})[0],'personal')
        self.assertEqual(p.classify(self.repo('Concentro'),{})[0],'work')
        self.assertEqual(p.classify(self.repo('Concentro-Inc'),{})[0],'work')
    def test_unknown_remote_does_not_inherit_personal_grants(self):
        r=self.repo('someone');self.assertEqual(p.classify(r,{'roots':{str(self.base):'personal'}})[0],'unknown')
    def test_explicit_mapping_and_symlink(self):
        r=self.repo('someone');alias=self.base/'alias';alias.symlink_to(r)
        self.assertEqual(p.classify(p.path(alias),{'repositories':{str(r):'work'}})[0],'work')
    def test_unknown_and_invalid_mapping(self):
        self.assertEqual(p.resolve('development/auto',self.base,'codex',{})['profile'],'development/unknown')
        with self.assertRaises(ValueError):p.resolve('development/auto',self.base,'codex',{'roots':{str(self.base):'other'}})
    def test_unknown_profile_gets_no_personal_or_work_specific_guidance(self):
        for harness in ('claude', 'codex'):
            result=p.resolve('development/unknown',self.base,harness,{})
            self.assertNotIn('development/personal.md',result['sources'])
            self.assertNotIn('development/work.md',result['sources'])
            self.assertNotIn('providers/claude-personal.md',result['sources'])
            self.assertNotIn('bin/agent-budget',result['instructions'])
            self.assertNotIn('bin/fanout',result['instructions'])
    def test_provider_specific_fragments(self):
        r=self.repo()
        codex=p.resolve('development/auto',r,'codex',{})
        claude=p.resolve('development/auto',r,'claude',{})
        self.assertNotIn('Above-Sonnet',codex['instructions'])
        self.assertIn('Above-Sonnet',claude['instructions'])
        self.assertNotIn('Post-PR Workflow',codex['instructions'])
    def test_budgeted_fanout_guidance_is_personal_only(self):
        mine=self.repo()
        personal=p.resolve('development/auto',mine,'claude',{})['instructions']
        work=p.resolve('development/auto',self.repo('Concentro-Inc'),'claude',{})['instructions']
        codex=p.resolve('development/auto',mine,'codex',{})['instructions']
        self.assertIn('bin/agent-budget allow',personal)
        self.assertNotIn('bin/agent-budget',work)
        self.assertNotIn('bin/fanout',work)
        self.assertNotIn('bin/agent-budget',codex)
        self.assertIn('Parallelize with Subagents',work)
    def test_runtime_does_not_contain_dev_guidance(self):
        r=p.resolve('runtime/slackagent',self.base,'codex',{})
        self.assertNotIn('Superset Workspaces',r['instructions'])
        self.assertNotIn('push `main` freely',r['instructions'])
        self.assertEqual(len(r['sources']),3)

    def test_done_check_is_available_to_interactive_development_only(self):
        for harness,bootstrap in (('claude','CLAUDE.md'),('codex','AGENTS.md')):
            entry=(p.ROOT/'instructions/bootstrap'/bootstrap).read_text(encoding='utf-8')
            self.assertIn('standalone `done?`',entry)
            self.assertIn('otherwise read and follow the self-destruct',entry)
            self.assertIn('skills/self-destruct/',entry)
            for profile in ('development/personal','development/work','development/unknown'):
                instructions=p.resolve(profile,self.base,harness,{})['instructions']
                self.assertIn('standalone `done?`',instructions)
                self.assertIn('do not run self-destruct',instructions)
            for profile in ('runtime/slackagent','runtime/text'):
                instructions=p.resolve(profile,self.base,harness,{})['instructions']
                self.assertNotIn('standalone `done?`',instructions)
    def test_machine_precedence_and_validation(self):
        self.assertEqual(p.machine({})[0],None if os.uname().sysname!='Darwin' else 'mac')
        os.environ['CLAUDE_CODE_REMOTE']='true'
        self.assertEqual(p.machine({}),('personal-cloud','CLAUDE_CODE_REMOTE'))
        self.assertEqual(p.machine({'machine':'work-mac'})[0],'work-mac')
        os.environ['AGENT_MACHINE']='personal-pc'
        self.assertEqual(p.machine({'machine':'work-mac'})[0],'personal-pc')
        os.environ.pop('AGENT_MACHINE')
        with self.assertRaises(ValueError):p.machine({'machine':'laptop'})
        os.environ['AGENT_MACHINE']='bogus'
        with self.assertRaises(ValueError):p.machine({})
    def test_unconfigured_macos_keeps_mac_rules(self):
        with patch.object(p.sys,'platform','darwin'):
            self.assertEqual(p.machine({})[0],'mac')
            r=p.resolve('development/work',self.base,'claude',{})
        self.assertIn('Superset Workspaces',r['instructions'])
    def test_machine_layer_in_development_not_runtime(self):
        for name,has_superset in (('work-mac',True),('personal-mac',True),('personal-pc',False),('personal-wsl',False),('personal-cloud',False)):
            r=p.resolve('development/personal',self.base,'claude',{'machine':name})
            self.assertEqual(r['machine'],name)
            self.assertEqual('Superset Workspaces' in r['instructions'],has_superset,name)
            self.assertTrue(any('/machine/' in s for s in r['sources']),name)
        for profile in ('runtime/slackagent','runtime/text'):
            r=p.resolve(profile,self.base,'claude',{'machine':'work-mac'})
            self.assertIsNone(r['machine']);self.assertFalse(any('/machine/' in s for s in r['sources']))
    def test_personal_wsl_composes_facts_for_both_harnesses_only_in_development(self):
        for harness in ('claude', 'codex'):
            for profile in ('development/personal', 'development/work', 'development/unknown'):
                result=p.resolve(profile,self.base,harness,{'machine':'personal-wsl'})
                self.assertEqual(result['machine'],'personal-wsl')
                self.assertTrue(any(source.endswith('/machine/personal-wsl.md') for source in result['sources']))
                self.assertIn('paradev-j3u-host.service',result['instructions'])
                self.assertNotIn('Superset Workspaces',result['instructions'])
            for profile in ('runtime/slackagent', 'runtime/text'):
                result=p.resolve(profile,self.base,harness,{'machine':'personal-wsl'})
                self.assertIsNone(result['machine'])
                self.assertNotIn('paradev-j3u-host.service',result['instructions'])
    def test_machine_does_not_change_classification(self):
        other,mine=self.repo('someone'),self.repo()
        for name in p.MACHINES:
            self.assertEqual(p.resolve('development/auto',other,'claude',{'machine':name})['profile'],'development/unknown')
            self.assertEqual(p.resolve('development/auto',mine,'claude',{'machine':name})['profile'],'development/personal')
    def test_lunch_money_only_on_personal_mac(self):
        for name,expected in (('personal-mac',True),('work-mac',False),('personal-cloud',False)):
            r=p.resolve('development/personal',self.base,'claude',{'machine':name})
            self.assertEqual('Lunch Money MCP Cache' in r['instructions'],expected,name)
    def test_spark_only_on_personal_mac(self):
        for name,expected in (('personal-mac',True),('work-mac',False),('personal-pc',False),('personal-wsl',False),('personal-cloud',False)):
            r=p.resolve('development/personal',self.base,'claude',{'machine':name})
            self.assertEqual('Spark CLI (personal Mac only)' in r['instructions'],expected,name)
    def test_machine_fragments_exist(self):
        for sources in p.MACHINE_SOURCES.values():
            for s in sources: self.assertTrue((p.ROOT/'instructions'/s).is_file(),s)
    def test_invariants_convention_in_development_not_runtime(self):
        mine=self.repo()
        for harness in ('claude','codex'):
            dev=p.resolve('development/auto',mine,harness,{})['instructions']
            self.assertIn('before fixing, list every code path that reaches this side effect',dev)
            for profile in ('runtime/slackagent','runtime/text'):
                self.assertNotIn('Invariants',p.resolve(profile,self.base,harness,{})['instructions'])
    def test_toml_array_of_inline_tables(self):
        # Python 3.11+ validates the exact syntax passed to Codex -c.
        import tomllib
        value=[{'path':'/a b','enabled':False}]
        self.assertEqual(tomllib.loads('x='+p.toml(value))['x'],value)
    def test_codex_isolation_and_prompt_integrity(self):
        r=p.resolve('runtime/text',self.base,'codex',{})
        args=p.runtime_args(r,'codex',['exec','-m','example','-c','model_reasoning_effort="high"','hello $(bad)'],{})
        self.assertIn('--ignore-user-config',args);self.assertIn('project_doc_max_bytes=0',args)
        self.assertIn('features.shell_tool=false',args)
        self.assertEqual(args[-2:],['--','hello $(bad)'])
        with self.assertRaises(ValueError):p.runtime_args(r,'codex',['exec','--dangerously-bypass-approvals-and-sandbox','hello'],{})
    def test_claude_isolation(self):
        r=p.resolve('runtime/text',self.base,'claude',{})
        args=p.runtime_args(r,'claude',['-p','hi','--tools','Bash','--setting-sources','project'],{})
        self.assertEqual(args[args.index('--tools')+1],'')
        self.assertIn('--safe-mode',args);self.assertNotIn('Bash',args)
        with self.assertRaises(ValueError):p.runtime_args(r,'claude',['--settings','bad'],{})
    def test_mcp_allowlist_and_text_calls(self):
        file=self.base/'mcp.json';file.write_text(json.dumps({'mcpServers':{'chrome-devtools':{'command':'chrome'}}}))
        with self.assertRaises(ValueError):p.runtime_mcp({},'claude',['--mcp-config',str(file)],False)
        self.assertEqual(p.runtime_mcp({},'claude',['--mcp-config',str(file)],True),({},[]))
        file.write_text(json.dumps({'mcpServers':{'mailcrush':{'command':'mailcrush'}}}))
        self.assertIn('mailcrush',p.runtime_mcp({},'claude',['--mcp-config',str(file)],False)[0])
    def test_installer_preserves_and_is_idempotent(self):
        spec=importlib.util.spec_from_file_location('installer',p.ROOT/'bin/install-agent-profiles')
        # extensionless entry point
        from importlib.machinery import SourceFileLoader
        loader=SourceFileLoader('installer',str(p.ROOT/'bin/install-agent-profiles'))
        spec=importlib.util.spec_from_loader('installer',loader);module=importlib.util.module_from_spec(spec);loader.exec_module(module)
        dest=self.home/'.claude/CLAUDE.md';dest.parent.mkdir();dest.write_text('local edits')
        module.install(p.ROOT,self.home)
        self.assertTrue(dest.is_symlink());self.assertEqual(dest.resolve(),p.ROOT/'instructions/bootstrap/CLAUDE.md')
        backups=list(dest.parent.glob('*.before-profiles-*'));self.assertEqual(backups[0].read_text(),'local edits')
        module.install(p.ROOT,self.home);self.assertEqual(len(list(dest.parent.glob('*.before-profiles-*'))),1)
        self.assertEqual((self.home / '.codex/AGENTS.md').resolve(),
                         p.ROOT / 'instructions/bootstrap/AGENTS.md')

    @unittest.skipIf(os.name == 'nt', 'Windows cannot exec a shebang script')
    def test_fake_cli_is_execed_and_exit_status_is_preserved(self):
        import sys
        fake=self.base/'custom-cli'
        fake.write_text('#!'+sys.executable+'\nimport sys,json,os\nif "--help" in sys.argv: print("--ignore-user-config --ignore-rules --strict-config");sys.exit(0)\nprint(json.dumps({"args":sys.argv[1:],"profile":os.environ["AGENT_PROFILE"]}))\nsys.exit(7)\n')
        fake.chmod(0o755)
        run=subprocess.run([sys.executable,str(p.ROOT/'bin/agent-profile'),'run','--profile','runtime/text','--harness','codex','--',str(fake),'exec','-m','example','literal $(bad)'],text=True,capture_output=True)
        self.assertEqual(run.returncode,7,run.stderr)
        data=json.loads(run.stdout)
        self.assertEqual(data['profile'],'runtime/text')
        self.assertIn('features.shell_tool=false',data['args'])
        self.assertEqual(data['args'][-1],'literal $(bad)')
    @unittest.skipIf(os.name == 'nt', 'Windows cannot exec a shebang script')
    def test_claude_connector_version_guard_fails_closed_and_allows_verified_override(self):
        import sys
        fake=self.base/'claude-fixture'
        fake.write_text('#!'+sys.executable+'\nimport sys,json\nif "--help" in sys.argv: print("--safe-mode --restricted --disable-slash-commands --strict-mcp-config --append-system-prompt");sys.exit(0)\nif "--version" in sys.argv: print("9.9.999 (fixture)");sys.exit(0)\nprint(json.dumps({"args":sys.argv[1:]}))\n')
        fake.chmod(0o755)
        mcp=self.base/'mcp.json'
        mcp.write_text(json.dumps({'mcpServers':{'mailcrush':{'command':'unused-fixture'}}}))
        config=self.base/'config.json'
        config.write_text('{}')
        command=[sys.executable,str(p.ROOT/'bin/agent-profile'),'run','--profile','runtime/slackagent','--harness','claude','--',str(fake),'-p','hello','--mcp-config',str(mcp)]
        with patch.dict(os.environ,{'AGENT_PROFILE_CONFIG':str(config)}):
            blocked=subprocess.run(command,text=True,capture_output=True)
            self.assertEqual(blocked.returncode,2)
            self.assertIn('needs a smoke check for version 9.9.999',blocked.stderr)
            self.assertEqual(blocked.stdout,'')
            config.write_text(json.dumps({'runtime':{'claude':{'verified_connector_version':'9.9.999'}}}))
            allowed=subprocess.run(command,text=True,capture_output=True)
            self.assertEqual(allowed.returncode,0,allowed.stderr)
            args=json.loads(allowed.stdout)['args']
            self.assertIn('--restricted',args)
            self.assertIn('--strict-mcp-config',args)
            self.assertEqual(args[args.index('--tools')+1],'')

    def test_worktree_uses_repository_owner(self):
        r=self.repo()
        subprocess.run(['git','-C',str(r),'-c','user.name=Test','-c','user.email=test@example.invalid','commit','--allow-empty','-qm','fixture'],check=True)
        wt=self.base/'worktree'
        subprocess.run(['git','-C',str(r),'worktree','add','-q','--detach',str(wt)],check=True)
        self.assertEqual(p.classify(wt,{})[0],'personal')

    def test_codex_mcp_translation_rejects_unknown_fields(self):
        self.assertEqual(p.codex_servers({'mailcrush':{'type':'http','url':'http://localhost:9999','headers':{'X-Example':'test'}}}),
                         {'mailcrush':{'url':'http://localhost:9999','http_headers':{'X-Example':'test'}}})
        with self.assertRaises(ValueError): p.codex_servers({'mailcrush':{'unknown':'bad'}})

    def test_bootstrap_glyph_contract_matches_provider_and_zen_style(self):
        import re
        provider = (p.ROOT/'instructions/providers/claude-development.md').read_text(encoding='utf-8')
        glyphs = re.findall(r'^\| ([^\x00-\x7f]\S*) \|', provider, re.MULTILINE)
        self.assertTrue(glyphs, 'provider status table must define the accepted glyphs')
        bootstrap = (p.ROOT/'instructions/bootstrap/CLAUDE.md').read_text(encoding='utf-8')
        codex_bootstrap = (p.ROOT/'instructions/bootstrap/AGENTS.md').read_text(encoding='utf-8')
        zen = (p.ROOT/'output-styles/zen.md').read_text(encoding='utf-8')
        for glyph in glyphs:
            self.assertIn(glyph, bootstrap)
            self.assertIn(glyph, codex_bootstrap)
            self.assertIn(glyph, zen, 'Zen status line must list glyph: '+glyph)

if __name__=='__main__':unittest.main()
