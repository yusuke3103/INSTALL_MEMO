#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT.parent

def fail(msg):
    raise ValueError(msg)

def git(*args, cwd=ROOT, check=True, raw=False):
    p = subprocess.run(['git', *map(str,args)], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and p.returncode:
        fail(f"git {' '.join(map(str,args))}: {p.stderr.decode(errors='replace').strip()} {p.stdout.decode(errors='replace').strip()}")
    return p.stdout if raw else p.stdout.decode(errors='surrogateescape').strip() if check else p

def token(s):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*',s) or '..' in s or s.endswith(('.', '.lock')):
        fail(f'Invalid name: {s}')
    return s

def oid(ref):
    return git('rev-parse','--verify',ref+'^{commit}')

def branch(ref):
    return git('show-ref','--verify','--quiet','refs/heads/'+ref,check=False).returncode == 0

def clean(path):
    if git('status','--porcelain',cwd=path):
        fail(f'作業ツリーが未確定: {path}')
    for name in ('CHERRY_PICK_HEAD','MERGE_HEAD','REVERT_HEAD','rebase-merge','rebase-apply','sequencer'):
        p=Path(git('rev-parse','--git-path',name,cwd=path))
        if (path/p).exists():
            fail(f'進行中の操作: {path}')

def worktree_path(ref):
    kind, name = ref.split("/", 1)
    return WORK / ("edit" if kind in ("fix", "custom") else kind) / name

def wt(ref, start=None):
    path=worktree_path(ref)
    if path.exists():
        if not branch(ref) or not (path/'.git').is_file():
            fail(f'既存パスを使用できません: {path}')
        if git('symbolic-ref','--short','HEAD',cwd=path) != ref or git('rev-parse','--git-common-dir',cwd=path) != git('rev-parse','--absolute-git-dir'):
            fail(f'異なる作業ツリー: {path}')
        clean(path)
    else:
        path.parent.mkdir(parents=True,exist_ok=True)
        if branch(ref):
            git('worktree','add',path,ref)
        else:
            git('worktree','add','-b',ref,path,start)
    return path

def load(name):
    p=ROOT/'config'/f'{name}.yml'
    d=yaml.safe_load(p.read_text())
    if not isinstance(d,dict) or not isinstance(d.get(name),list):
        fail(f'Invalid YAML: {p}')
    return d[name]

def save(name, rows):
    p=ROOT/'config'/f'{name}.yml'
    with tempfile.NamedTemporaryFile('w',dir=p.parent,delete=False,encoding='utf-8') as f:
        yaml.safe_dump({name:rows},f,allow_unicode=True,sort_keys=False)
    os.replace(f.name,p)

def catalog():
    out={}
    for name,kind in [('fixes','fix'),('customizations','custom')]:
        for row in load(name):
            i=token(row['id'])
            if i in out: fail(f'重複ID: {i}')
            out[i]=(kind,row)
    return out

def versions():
    rows=load('versions')
    result={}
    for r in rows:
        v=token(r['version'])
        if v in result: fail(f'重複バージョン: {v}')
        result[v]=r
    return result

def source_ref(s):
    if not re.fullmatch(r'(vendor|fix|custom|release)/[A-Za-z0-9][A-Za-z0-9._-]*',s):
        fail('起点は vendor/fix/custom/release ブランチを指定')
    token(s.split('/')[1])
    if not branch(s): fail(f'ブランチなし: {s}')
    return oid(s)

def import_vendor(a):
    v=token(a.version)
    rows=load('versions')
    if branch('vendor/'+v) or v in versions(): fail('登録済みバージョン')
    src=Path(a.source).resolve()
    if not src.is_dir() or not any(src.iterdir()): fail('製品ディレクトリが空')
    if any(p.name=='.git' for p in src.rglob('*')): fail('製品に .git を含めないでください')
    if any(p.is_symlink() for p in src.rglob('*')): fail('製品内のシンボリックリンクは未対応')
    if src==WORK or src in WORK.parents or WORK in src.parents and any(src==WORK/k or WORK/k in src.parents for k in ('vendor','release','edit','fix','custom')):
        fail('製品は作業ツリー外から指定してください')
    ref='vendor/'+v
    path=WORK/ref
    if path.exists(): fail('作業パスが存在')
    path.parent.mkdir(parents=True,exist_ok=True)
    git('worktree','add','--detach',path,'main')
    git('switch','--orphan',ref,cwd=path)
    shutil.copytree(src,path,dirs_exist_ok=True,copy_function=shutil.copy2)
    git('add','-f','-A',cwd=path)
    git('commit','--allow-empty','-m',f'vendor: PowerCMS {v}',cwd=path)
    rows.append({'version':v,'supported':True})
    save('versions',rows)
    print(f'登録: {ref}; config を確認して main にコミットしてください')

def create(a,kind):
    i=token(a.id)
    c=catalog()
    if i in c or branch(kind+'/'+i): fail('登録済みID')
    base=source_ref(a.base)
    if a.base.startswith('vendor/') or a.base.startswith('release/'):
        version=a.base.split('/')[1]
    else:
        parent=a.base.split('/')[1]
        if parent not in c or c[parent][0]!=a.base.split('/')[0]: fail('起点が台帳未登録')
        version=c[parent][1]['source_version']
        if c[parent][1].get('commit')!=base: fail('起点の確定コミットを台帳に登録してください')
    deps=list(dict.fromkeys(a.depends_on+([a.base.split('/')[1]] if a.base.startswith(('fix/','custom/')) else [])))
    for d in deps:
        if d not in c: fail(f'依存IDなし: {d}')
        dep=c[d][1].get('commit')
        if not dep or git('merge-base','--is-ancestor',dep,base,check=False).returncode:
            fail(f'起点履歴に依存コミットなし: {d}（必要な変更を含む起点を用意してください）')
    targets=a.targets or [version]
    for v in targets:
        if v not in versions(): fail(f'未登録バージョン: {v}')
    path=wt(kind+'/'+i,base)
    name='fixes' if kind=='fix' else 'customizations'
    rows=load(name)
    rows.append(dict(id=i,title=a.title or i,source_version=version,base_commit=base,commit=None,targets=targets,integrated_in=[],depends_on=deps))
    save(name,rows)
    print(f'{path}\n修正を1コミットにまとめ、台帳の commit に git rev-parse HEAD の値を記入してください。')

def ordered(c,ids):
    seen=set(); active=set(); out=[]
    def visit(i):
        if i in active: fail(f'循環依存: {i}')
        if i in seen: return
        if i not in c: fail(f'未登録依存: {i}')
        active.add(i)
        for d in c[i][1].get('depends_on',[]): visit(d)
        active.remove(i); seen.add(i); out.append(i)
    for i in ids: visit(i)
    return out

def commit(c,i):
    kind,r=c[i]
    h=r.get('commit')
    if not isinstance(h,str) or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}',h): fail(f'{i}: commit 未確定')
    if oid(kind+'/'+i)!=h: fail(f'{i}: ブランチ先端と台帳が不一致')
    if git('rev-list','--parents','-n','1',h).split()!=[h,r.get('base_commit')]: fail(f'{i}: 起点から1コミットにしてください')
    return h

def state(c,i,v):
    _,r=c[i]
    if v in r.get('integrated_in',[]): return '製品修正済み'
    if v not in r.get('targets',[]): return '対象外'
    ref='release/'+v
    if not branch(ref): return '未構築'
    h=r.get('commit')
    if not h: return '未確定'
    # 明示的な適用・取消台帳をコミット trailer で追跡
    logs=git('log','--format=%B%x00','vendor/'+v+'..'+ref).split('\0')
    for msg in logs:
        if f'PowerCMS-Revert: {i}' in msg.splitlines(): return '未適用'
        if f'PowerCMS-Apply: {i} {h}' in msg.splitlines(): return '適用済み'
    return '未適用'

def apply(v,ids,c):
    todo=ordered(c,ids)
    for i in todo:
        s=state(c,i,v)
        if s in ('製品修正済み','適用済み'): continue
        if v not in c[i][1].get('targets',[]): fail(f'{i}: {v} は依存修正の対象外')
        commit(c,i)
    path=wt('release/'+v,'vendor/'+v)
    for i in todo:
        if state(c,i,v) in ('製品修正済み','適用済み'): continue
        h=commit(c,i)
        p=git('cherry-pick','-x',h,cwd=path,check=False)
        if p.returncode:
            print(f'{v}: {i} 競合または空コミット。{path} で解消してください。\n'
                  f'git cherry-pick --continue 後、git commit --amend --no-edit --trailer "PowerCMS-Apply: {i} {h}"\n'
                  '空の場合は内容確認後 cherry-pick --skip し、--allow-empty の記録コミットを作成。中止は git cherry-pick --abort。',file=sys.stderr)
            return False
        git('commit','--amend','--no-edit','--trailer',f'PowerCMS-Apply: {i} {h}',cwd=path)
        print(f'{v}: {i} 適用（要レビュー・テスト）')
    return True

def backport(a):
    c=catalog()
    if a.id not in c: fail('未登録ID')
    vs=versions()
    targets=a.versions or c[a.id][1]['targets']
    ok=True
    for v in targets:
        if v not in vs: fail(f'未登録: {v}')
        if not vs[v].get('supported',True): print(f'{v}: 保守対象外'); continue
        try:
            ok=apply(v,[a.id],c) and ok
        except ValueError as e:
            print(f'{v}: {e}',file=sys.stderr); ok=False
    return 0 if ok else 1

def build(a):
    v=token(a.version)
    if v not in versions(): fail('未登録バージョン')
    if not versions()[v].get('supported',True): fail('保守対象外')
    c=catalog()
    return 0 if apply(v,[i for i,(_,r) in c.items() if v in r.get('targets',[])],c) else 1

def status(a):
    c=catalog(); vs=versions()
    print('ID\t'+'\t'.join(vs))
    for i in c: print(i+'\t'+'\t'.join(state(c,i,v) for v in vs))
    for v in vs:
        p=WORK/'release'/v
        if p.exists() and git('diff','--name-only','--diff-filter=U',cwd=p): print(f'{v}: 競合あり')

def export(a):
    v=token(a.version)
    if v not in versions(): fail('未登録バージョン')
    release_path=WORK/'release'/v
    if release_path.exists(): clean(release_path)
    end=oid('release/'+v)
    base=oid(a.base or 'vendor/'+v)
    if git('merge-base','--is-ancestor',base,end,check=False).returncode: fail('配布元がreleaseの祖先ではありません')
    if git('merge-base','--is-ancestor','vendor/'+v,base,check=False).returncode: fail('同一製品バージョンの基点を指定')
    raw=git('diff','--name-status','--no-renames','-z',base,end,raw=True).split(b'\0')
    files=[]
    def blob(ref,p):
        return git('show',ref+':'+p,raw=True)
    def sha(b): return hashlib.sha256(b).hexdigest()
    out=Path(a.output).resolve() if a.output else WORK/'dist'/f'powercms-{v}-{end[:12]}.zip'
    out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists(): fail('出力済みファイルを上書きしません')
    with tempfile.NamedTemporaryFile(dir=out.parent,delete=False) as f: tmp=Path(f.name)
    try:
        with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED) as z:
            for n in range(0,len(raw)-1,2):
                s,p=raw[n].decode(),raw[n+1].decode()
                if s not in ('A','M','D','T'): fail(f'未対応変更: {s}')
                if p.startswith('/') or '..' in Path(p).parts or '\\' in p: fail('危険なパス')
                entry={'path':p,'status':s,'before_sha256':None,'after_sha256':None}
                for ref,key in [(base,'before'),(end,'after')]:
                    if (key=='before' and s=='A') or (key=='after' and s=='D'): continue
                    mode=git('ls-tree',ref,'--',p).split()[0]
                    if mode not in ('100644','100755'): fail(f'特殊ファイル未対応: {p}')
                    data=blob(ref,p); entry[key+'_sha256']=sha(data); entry[key+'_mode']=mode
                    if key=='after':
                        info=zipfile.ZipInfo('files/'+p); info.create_system=3; info.external_attr=int(mode,8)<<16; info.compress_type=zipfile.ZIP_DEFLATED
                        z.writestr(info,data)
                files.append(entry)
            z.writestr('manifest.json',json.dumps(dict(version=v,base=base,target=end,files=files),ensure_ascii=False,indent=2))
        os.link(tmp,out)
    finally: tmp.unlink(missing_ok=True)
    print(out)

def cleanup(a):
    kind,i=a.ref.split('/',1)
    if kind not in ('fix','custom','vendor','release'): fail('対象外')
    token(i)
    p=worktree_path(a.ref)
    if not (p/'.git').is_file(): fail('Worktreeなし')
    if git('symbolic-ref','--short','HEAD',cwd=p)!=a.ref: fail('ブランチ不一致')
    clean(p)
    git('worktree','remove',p)
    print('Worktreeのみ削除: '+str(p))

def is_ancestor(ancestor, descendant):
    result = git(
        'merge-base',
        '--is-ancestor',
        ancestor,
        descendant,
        check=False
    )

    return result.returncode == 0


def sync(a):
    versions = load('versions')
    fixes = load('fixes')
    customizations = load('customizations')

    version_map = {
        row['version']: row
        for row in versions
    }

    registered = {
        row['id']: row
        for row in fixes + customizations
    }

    # ローカルブランチ一覧を取得
    branches = git(
        'for-each-ref',
        '--format=%(refname:short)',
        'refs/heads/'
    ).splitlines()

    vendor_branches = [
        ref for ref in branches
        if ref.startswith('vendor/')
    ]

    release_branches = [
        ref for ref in branches
        if ref.startswith('release/')
    ]

    edit_branches = [
        ref for ref in branches
        if ref.startswith(('fix/', 'custom/'))
    ]

    # vendorブランチからバージョン情報を取得
    vendor_commits = {}

    for ref in vendor_branches:
        version = ref.split('/', 1)[1]

        vendor_commits[version] = oid(ref)

        if version not in version_map:
            row = {
                'version': version,
                'supported': True
            }

            versions.append(row)
            version_map[version] = row

            print(f'[ADD] {ref}')

    # 修正・カスタマイズブランチのコミット取得
    edit_commits = {
        ref: oid(ref)
        for ref in edit_branches
    }

    for ref, commit_id in edit_commits.items():
        kind, edit_id = ref.split('/', 1)

        # 登録済みの情報は上書きしない
        if edit_id in registered:
            current = registered[edit_id]

            if current.get('commit') != commit_id:
                print(
                    f'[WARN] {ref}: '
                    '台帳と最新コミットが異なります'
                )

            continue

        # 修正元のvendorを特定
        source_versions = [
            version
            for version, vendor_commit
            in vendor_commits.items()
            if is_ancestor(vendor_commit, commit_id)
        ]

        if len(source_versions) != 1:
            print(
                f'[WARN] {ref}: '
                '修正元バージョンを特定できません'
            )
            continue

        source_version = source_versions[0]

        # 最新コミットの親を取得
        parents = git(
            'rev-list',
            '--parents',
            '-n',
            '1',
            commit_id
        ).split()

        if len(parents) != 2:
            print(
                f'[WARN] {ref}: '
                '単一親コミットではありません'
            )
            continue

        base_commit = parents[1]

        # 修正前ブランチを推定
        base_candidates = {
            vendor_commits[source_version]
        }

        base_candidates.update(
            other_commit
            for other_ref, other_commit
            in edit_commits.items()
            if other_ref != ref
            and other_commit != commit_id
        )

        if base_commit not in base_candidates:
            print(
                f'[WARN] {ref}: '
                '修正元が不明、または複数修正コミットがあります'
            )
            continue

        # 依存関係を特定
        depends_on = [
            other_ref.split('/', 1)[1]
            for other_ref, other_commit
            in edit_commits.items()
            if other_ref != ref
            and other_commit != commit_id
            and other_commit == base_commit
        ]

        # コミットメッセージをタイトルに使用
        title = git(
            'log',
            '-1',
            '--format=%s',
            commit_id
        )

        # 修正元バージョンを初期対象とする
        targets = {source_version}

        # releaseへの適用履歴を確認
        for release_ref in release_branches:
            version = release_ref.split('/', 1)[1]

            if version not in vendor_commits:
                continue

            if is_ancestor(commit_id, release_ref):
                targets.add(version)
                continue

            messages = git(
                'log',
                '--format=%B',
                f'vendor/{version}..{release_ref}'
            )

            if (
                f'(cherry picked from commit {commit_id})'
                in messages
            ):
                targets.add(version)

            elif (
                f'PowerCMS-Apply: {edit_id} {commit_id}'
                in messages
            ):
                targets.add(version)

        # YAML登録情報
        row = {
            'id': edit_id,
            'title': title,
            'source_version': source_version,
            'base_commit': base_commit,
            'commit': commit_id,
            'targets': sorted(targets),
            'integrated_in': [],
            'depends_on': sorted(set(depends_on))
        }

        if kind == 'fix':
            fixes.append(row)
        else:
            customizations.append(row)

        registered[edit_id] = row

        print(
            f'[ADD] {ref} '
            f'source={source_version} '
            f'targets={",".join(sorted(targets))}'
        )

    # 消失したブランチを確認
    for kind, rows in [
        ('fix', fixes),
        ('custom', customizations)
    ]:
        for row in rows:
            ref = f"{kind}/{row['id']}"

            if ref not in branches:
                print(f'[WARN] ブランチなし: {ref}')

    # YAML出力
    if a.dry_run:
        print('\n--- versions.yml ---')
        print(yaml.safe_dump(
            {'versions': versions},
            allow_unicode=True,
            sort_keys=False
        ))

        print('\n--- fixes.yml ---')
        print(yaml.safe_dump(
            {'fixes': fixes},
            allow_unicode=True,
            sort_keys=False
        ))

        print('\n--- customizations.yml ---')
        print(yaml.safe_dump(
            {'customizations': customizations},
            allow_unicode=True,
            sort_keys=False
        ))

        print('[INFO] dry-run: ファイルは更新していません')

    else:
        save('versions', versions)
        save('fixes', fixes)
        save('customizations', customizations)

        print('[SUCCESS] YAML同期完了')

def main():
    if git('symbolic-ref','--short','HEAD')!='main': fail('管理ディレクトリはmainを使用')
    p=argparse.ArgumentParser(); sub=p.add_subparsers(dest='cmd',required=True)
    q=sub.add_parser('import-vendor'); q.add_argument('version'); q.add_argument('source')
    for k in ('fix','custom'):
        q=sub.add_parser('create-'+k); q.add_argument('id'); q.add_argument('base'); q.add_argument('--title'); q.add_argument('--targets',nargs='+'); q.add_argument('--depends-on',nargs='*',default=[])
    q=sub.add_parser('backport'); q.add_argument('id'); q.add_argument('versions',nargs='*')
    q=sub.add_parser('build-release'); q.add_argument('version')
    q=sub.add_parser('export-patch'); q.add_argument('version'); q.add_argument('--base'); q.add_argument('--output')
    q=sub.add_parser('cleanup'); q.add_argument('ref')
    sub.add_parser('status')
    a=p.parse_args()
    return {'import-vendor':import_vendor,'create-fix':lambda a:create(a,'fix'),'create-custom':lambda a:create(a,'custom'),'backport':backport,'build-release':build,'export-patch':export,'cleanup':cleanup,'status':status}[a.cmd](a) or 0

if __name__=='__main__':
    try: sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError, yaml.YAMLError) as e:
        print(f'ERROR: {e}',file=sys.stderr); sys.exit(1)
