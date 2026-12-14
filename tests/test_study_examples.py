"""Focused factory contracts; no backend calculation or licensed fixtures."""
import json
import numpy as np
import math
import pytest
from anymarine import reference_comparison as reference
from anymarine.study_examples import l01_study, run_modes, l01_mass_properties, PRIMARY_EXAMPLES
from anymarine.domain import ProjectModel
from anymarine.persistence import ProjectStore
from anymarine.mass_properties import BodyMassProperties

@pytest.fixture
def comparison(tmp_path):
    data=reference.build(title='Synthetic test reference',notes=['Synthetic fixture only'],
        body=dict(name='L01 default vessel',mass_kg=1000.,centre_of_mass_m=[1.,0.,-1.],
            display_mesh=dict(positions=[[0.,-2.,-2.],[4.,-2.,-2.],[0.,2.,0.]],triangles=[[0,1,2]])),
        periods_s=[5.],headings_deg=[0.],sources=[dict(label='fixture',program='fixture',version='1',
            method='synthetic test',details={},raos=[[[[0.,0.] for _ in range(6)]]])])
    path=tmp_path/'reference.json';reference.write(data,path);return path


def test_primary_entries():
    assert PRIMARY_EXAMPLES[0][0]=="bulker"
    assert len(set(k for k,_ in PRIMARY_EXAMPLES))==len(PRIMARY_EXAMPLES)


def test_pair_and_roundtrip(comparison, tmp_path):
    example=l01_study(comparison,count=2)
    p=example.project
    assert p.bodies[0].body_id != p.bodies[1].body_id
    assert p.bodies[0].reference_position[1] < p.bodies[1].reference_position[1]
    assert p.linear_inputs is None and p.results == ()
    store=ProjectStore(tmp_path/'saved');store.save(p)
    assert store.load().to_dict()==p.to_dict()
    assert not next(m for m in run_modes(p) if m.key=='reference').available
    assert not next(m for m in run_modes(p) if m.key=='native').available


def test_spread_topology_and_independent_serialization(comparison, tmp_path):
    p=l01_study(comparison,moored=True).project
    mooring=p.native_inputs.mooring.to_dict()
    lines=mooring['data']['lines']
    assert len(lines)==4
    for line in lines:
        assert sum(line['rest_lengths'])==1000.
        assert line['endpoints'][0]['position'][2]==-200.
        assert line['endpoints'][-1]['body_id']==p.bodies[0].body_id
        assert line['endpoints'][-1]['point_body'][2]==-5.
        assert line['axial_rigidity']==[1e8,1e8]
        a=line['endpoints'][0]['position']; f=line['endpoints'][-1]['point_body']
        assert math.dist(a,f)<1000.
    lines[0]['rest_lengths'][0]=1.
    assert lines[1]['rest_lengths']==[500.,500.]
    assert p.native_inputs.mooring.to_dict()['data']['lines'][0]['rest_lengths']==[500.,500.]
    store=ProjectStore(tmp_path/'saved');store.save(p)
    assert store.load().to_dict()==p.to_dict()


def test_readiness_mass_and_no_fake_fluid(comparison):
    props=BodyMassProperties((1.,0.,-1.),((100.,0.,0.),(0.,200.,0.),(0.,0.,250.)))
    p=l01_study(comparison,mass_properties=props).project
    modes={m.key:m for m in run_modes(p,reference_available=True)}
    assert modes['reference'].available and modes['native'].available
    assert not modes['static'].available and not modes['linear'].available
    assert p.native_inputs.potential_flow is None


def test_spatial_mass_to_cg_and_refuse_wrong_source(comparison,tmp_path):
    data=reference.load(comparison)['body']
    m=1000.; cg=[1.,0.,-1.]
    # Explicit full tensor, nonzero CG coupling and off-diagonal CG inertia.
    I=[[1100.,2.,1003.],[2.,2200.,4.],[1003.,4.,1300.]]
    cross=[[0.,1.,0.],[-1.,0.,-1.],[0.,1.,0.]]
    M=[[0.]*6 for _ in range(6)]
    for i in range(3):
        M[i][i]=m
        for j in range(3):
            M[i][j+3]=-m*cross[i][j];M[j+3][i]=M[i][j+3];M[i+3][j+3]=I[i][j]
    path=tmp_path/'mass.json'
    path.write_text(json.dumps(dict(body=dict(mass_kg=m,centre_of_mass_m=cg,inertia_matrix_si=M))))
    props=l01_mass_properties(path,data)
    assert props.inertia_cg_body[0]==pytest.approx([100.,2.,3.])
    data['mass_kg']=999.
    with pytest.raises(ValueError,match='does not match'):l01_mass_properties(path,data)


def test_invalid_count_and_tampering_refused(comparison):
    with pytest.raises(ValueError):l01_study(comparison,count=2,moored=True)
    with pytest.raises(ValueError):l01_study(comparison,count=True)
    with pytest.raises(ValueError):l01_study(comparison,moored='false')
    data=json.loads(comparison.read_text());data['body']['mass_kg']*=2
    comparison.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='hash'):l01_study(comparison)


def test_wrong_vessel_and_mass_frame_refused(comparison):
    props=BodyMassProperties((0.,0.,0.),((100.,0.,0.),(0.,200.,0.),(0.,0.,250.)))
    with pytest.raises(ValueError,match='CG does not match'):
        l01_study(comparison,mass_properties=props)
    data=reference.load(comparison);data['body']['name']='Another vessel'
    data['artifact_hash']=reference.artifact_hash(data);reference.write(data,comparison)
    with pytest.raises(ValueError,match='not another vessel'):l01_study(comparison)



def test_qt_catalog_loading_never_submits(comparison, monkeypatch):
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication
    from anymarine.qtapp.mainwindow import MainWindow
    app=QApplication.instance() or QApplication([])
    win=MainWindow(viewer_backend='software')
    monkeypatch.setattr(win,'_confirm_discard',lambda:True)
    monkeypatch.setattr(win,'_l01_reference_candidates',lambda:[comparison])
    monkeypatch.setattr(win,'_remember_l01_reference',lambda path:None)
    # Test fixture intentionally has a different mass than installed local L01.
    monkeypatch.setattr('anymarine.study_examples.l01_mass_properties',lambda *args:None)
    def forbidden(*args,**kwargs):raise AssertionError('loading submitted calculation')
    for name in ('submit_native','submit_equilibrium','submit_hams','submit'):
        monkeypatch.setattr(win._job_manager,name,forbidden)
    actions=[a for a in win._examples_menu.actions() if not a.isSeparator()]
    assert [a.text() for a in actions[:len(PRIMARY_EXAMPLES)]]==[label for _,label in PRIMARY_EXAMPLES]
    assert actions[len(PRIMARY_EXAMPLES)].menu().title()=='Advanced examples'
    win.load_l01_study_example(count=2)
    assert len(win._project.bodies)==2
    notices=[]
    monkeypatch.setattr(win,'_notify_info',lambda *args:notices.append(args))
    win._run_linear_job()
    assert notices and 'Physical hydrodynamic inputs required' in notices[-1][0]
    assert win._project.linear_inputs is None
    win.load_l01_study_example(moored=True)
    assert len(win._project.native_inputs.mooring.to_dict()['data']['lines'])==4
    win._dirty=False;win.close();app.processEvents()


def test_native_refined_lid_folder_is_the_single_vessel_default(comparison, monkeypatch, tmp_path):
    pytest.importorskip('PySide6')
    from pathlib import Path
    from PySide6.QtWidgets import QApplication
    from anymarine.qtapp.mainwindow import MainWindow
    app=QApplication.instance() or QApplication([])
    win=MainWindow(viewer_backend='software')
    native=tmp_path/'native';native.mkdir()
    (native/'reference_comparison.json').write_bytes(comparison.read_bytes())
    seen=[]
    monkeypatch.setattr(win,'_confirm_discard',lambda:True)
    monkeypatch.setattr(win,'_l01_reference_candidates',lambda:[tmp_path/'older.json'])
    monkeypatch.setattr(win,'_remember_l01_reference',lambda path:None)
    monkeypatch.setattr('anymarine.study_examples.l01_mass_properties',lambda *args:None)
    monkeypatch.setattr('anymarine.l01_rao.load_inputs',lambda *args:seen.append([Path(a) if isinstance(a,(str,Path)) else a for a in args]) or (_ for _ in ()).throw(ValueError('stop')))
    monkeypatch.delenv('ANYMARINE_L01_REFERENCE_COMPARISON',raising=False)
    monkeypatch.delenv('ANYMARINE_L01_COEFFICIENTS',raising=False)
    monkeypatch.setenv('ANYMARINE_L01_REFINED_DIR',str(native))
    try:
        assert win._l01_native_dir()==native
        win.load_l01_study_example()                       # single vessel: the native band
        assert seen[-1][0]==native/'reference_comparison.json'
        assert seen[-1][2]==MainWindow.L01_NATIVE_COEFFICIENTS            # the packaged ANYhydro coefficients
        n=len(seen)
        monkeypatch.setattr(win,'_l01_reference_candidates',lambda:[comparison])
        win.load_l01_study_example(count=2)                # pair and mooring never use the head-sea band
        win.load_l01_study_example(moored=True)
        assert len(seen)==n
        monkeypatch.setenv('ANYMARINE_L01_REFERENCE_COMPARISON',str(comparison))
        assert win._l01_native_dir() is None               # the older prepared route wins when set
        monkeypatch.delenv('ANYMARINE_L01_REFERENCE_COMPARISON')
        monkeypatch.setenv('ANYMARINE_L01_REFINED_DIR',str(tmp_path/'absent'))
        assert win._l01_native_dir() is None
    finally:
        win._dirty=False;win.close();app.processEvents()


@pytest.mark.parametrize('case', ['env_set', 'native_present', 'native_absent', 'native_invalid'])
def test_advanced_comparison_prefers_native_refined_lid(comparison, monkeypatch, tmp_path, case):
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication
    from anymarine.qtapp.mainwindow import MainWindow
    app=QApplication.instance() or QApplication([])
    def titled(title,name):
        data=reference.load(comparison);data['title']=title;data['artifact_hash']=reference.artifact_hash(data)
        return reference.write(data,tmp_path/name)
    older=titled('Older prepared','older.json');native_ref=titled('Native refined lid','native.json')
    folder=tmp_path/'native';folder.mkdir()
    monkeypatch.delenv('ANYMARINE_L01_REFERENCE_COMPARISON',raising=False)
    monkeypatch.setenv('ANYMARINE_L01_REFINED_DIR',str(folder if case!='native_absent' else tmp_path/'absent'))
    if case in ('native_present','env_set'):
        (folder/'reference_comparison.json').write_bytes(native_ref.read_bytes())
    if case=='native_invalid':
        (folder/'reference_comparison.json').write_text('{"not": "an artifact"}')
    if case=='env_set':
        monkeypatch.setenv('ANYMARINE_L01_REFERENCE_COMPARISON',str(older))
    win=MainWindow(viewer_backend='software')
    monkeypatch.setattr(win,'_confirm_discard',lambda:True)
    monkeypatch.setattr(win,'_remember_l01_reference',lambda path:None)
    monkeypatch.setattr(win,'_l01_reference_candidates',lambda:[older])
    try:
        win.load_l01_reference_example()
        expected='Native refined lid' if case=='native_present' else 'Older prepared'
        assert win._rao.reference_view.data['title']==expected
        log=win._diagnostics.toPlainText()
        assert ('native refined-lid head-sea comparison' in log)==(case=='native_present')
        assert ('Native refined-lid comparison refused' in log)==(case=='native_invalid')
    finally:
        win._dirty=False;win.close();app.processEvents()


def test_native_selection_never_overwrites_the_remembered_older_fallback(comparison, monkeypatch, tmp_path):
    """Sequential: native ok, native invalid, native absent, with the real setting lookup (ini file in tmp)."""
    pytest.importorskip('PySide6')
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    import anymarine.qtapp.mainwindow as module
    from anymarine.qtapp.mainwindow import MainWindow
    app=QApplication.instance() or QApplication([])
    def titled(title,name):
        data=reference.load(comparison);data['title']=title;data['artifact_hash']=reference.artifact_hash(data)
        return reference.write(data,tmp_path/name)
    older=titled('Older prepared','older.json');native_ref=titled('Native refined lid','native.json')
    folder=tmp_path/'native';folder.mkdir();target=folder/'reference_comparison.json'
    QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,str(tmp_path/'settings'))
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    monkeypatch.setattr(module,'__file__','C:/venv/Lib/site-packages/anymarine/qtapp/mainwindow.py')  # installed layout
    monkeypatch.delenv('ANYMARINE_L01_REFERENCE_COMPARISON',raising=False)
    monkeypatch.setenv('ANYMARINE_L01_REFINED_DIR',str(folder))
    setting=lambda:str(QSettings('ANYmarine','ANYmarine').value(MainWindow.L01_SETTING,''))
    QSettings('ANYmarine','ANYmarine').setValue(MainWindow.L01_SETTING,str(older))
    win=MainWindow(viewer_backend='software')
    notices=[]
    monkeypatch.setattr(win,'_confirm_discard',lambda:True)
    monkeypatch.setattr(win,'_notify_info',lambda *a:notices.append(('info',a)))
    monkeypatch.setattr(win,'_notify_warning',lambda *a:notices.append(('warning',a)))
    chooser=[]
    monkeypatch.setattr(win,'_ask_open_file',lambda *a:chooser.append(a) or '')
    monkeypatch.setattr('anymarine.study_examples.l01_mass_properties',lambda *args:None)
    shown=lambda:win._rao.reference_view.data['title']
    try:
        target.write_bytes(native_ref.read_bytes())                      # 1. native valid
        win.load_l01_reference_example()
        assert shown()=='Native refined lid' and setting()==str(older)
        win.load_l01_study_example()                                    # the study example must not remember it either
        assert setting()==str(older)
        target.write_text('{"not": "an artifact"}')                      # 2. native invalid: the older one is shown
        win.load_l01_reference_example()
        log=win._diagnostics.toPlainText()
        assert shown()=='Older prepared' and setting()==str(older) and not chooser
        assert 'Native refined-lid comparison refused' in log and str(older.name) in log
        target.unlink()                                                  # 3. native absent: still the older one
        win.load_l01_reference_example()
        assert shown()=='Older prepared' and setting()==str(older) and not chooser
        target.write_text('{"not": "an artifact"}')                      # 4. invalid and nothing older to fall back to
        QSettings('ANYmarine','ANYmarine').remove(MainWindow.L01_SETTING)
        before=len(notices)
        win.load_l01_reference_example()
        assert chooser and not any(str(older.name) in str(n) for _,n in notices[before:])
        assert any('refused' in str(n) and 'no older' in str(n) for _,n in notices[before:])
        assert setting()==''
        # a remembered path from an earlier version that points at the refused native file is not retried
        QSettings('ANYmarine','ANYmarine').setValue(MainWindow.L01_SETTING,str(target))
        chooser.clear()
        win.load_l01_reference_example()
        assert chooser
    finally:
        QSettings.setDefaultFormat(QSettings.Format.NativeFormat)
        win._dirty=False;win.close();app.processEvents()


def _real_settings_window(comparison, monkeypatch, tmp_path):
    """MainWindow with the real candidate discovery and setting lookup (ini in tmp, installed layout)."""
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    import anymarine.qtapp.mainwindow as module
    from anymarine.qtapp.mainwindow import MainWindow
    app=QApplication.instance() or QApplication([])
    def titled(title,name):
        data=reference.load(comparison);data['title']=title;data['artifact_hash']=reference.artifact_hash(data)
        return reference.write(data,tmp_path/name)
    QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,str(tmp_path/'settings'))
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    monkeypatch.setattr(module,'__file__','C:/venv/Lib/site-packages/anymarine/qtapp/mainwindow.py')
    monkeypatch.delenv('ANYMARINE_L01_REFERENCE_COMPARISON',raising=False)
    monkeypatch.delenv('ANYMARINE_L01_COEFFICIENTS',raising=False)
    folder=tmp_path/'native';folder.mkdir()
    monkeypatch.setenv('ANYMARINE_L01_REFINED_DIR',str(folder))
    win=MainWindow(viewer_backend='software')
    notices=[]
    monkeypatch.setattr(win,'_confirm_discard',lambda:True)
    monkeypatch.setattr(win,'_notify_info',lambda *a:notices.append(('info',a)))
    monkeypatch.setattr(win,'_notify_warning',lambda *a:notices.append(('warning',a)))
    monkeypatch.setattr(win,'_ask_open_file',lambda *a:'')
    monkeypatch.setattr('anymarine.study_examples.l01_mass_properties',lambda *args:None)
    return app,win,notices,titled,folder,QSettings


def test_invalid_older_fallback_is_reported_and_never_claimed_as_shown(comparison, monkeypatch, tmp_path):
    pytest.importorskip('PySide6')
    app,win,notices,titled,folder,QSettings=_real_settings_window(comparison,monkeypatch,tmp_path)
    from anymarine.qtapp.mainwindow import MainWindow
    try:
        good=titled('Some earlier view','good.json')
        QSettings('ANYmarine','ANYmarine').setValue(MainWindow.L01_SETTING,str(good))
        win.load_l01_reference_example()                       # something valid is on screen first
        assert win._rao.reference_view.data['title']=='Some earlier view'
        older=tmp_path/'older.json';older.write_text('{"not": "an artifact"}')
        QSettings('ANYmarine','ANYmarine').setValue(MainWindow.L01_SETTING,str(older))
        (folder/'reference_comparison.json').write_text('{"also": "invalid"}')
        before=len(notices)
        win.load_l01_reference_example()
        log=win._diagnostics.toPlainText()
        assert 'showing the older prepared comparison' not in log          # never claimed before it validated
        text=' '.join(str(n) for k,n in notices[before:] if k=='warning')
        assert 'Native refined-lid comparison refused' in text and 'older.json' in text
        assert 'also failed' in text and 'unchanged' in text
        assert win._rao.reference_view.data['title']=='Some earlier view'   # what is still on screen
        older.unlink()
        older.write_bytes(good.read_bytes())                              # a valid older one is claimed after loading
        win.load_l01_reference_example()
        assert 'showing the older prepared comparison' in win._diagnostics.toPlainText()
        assert win._rao.reference_view.data['title']=='Some earlier view'
    finally:
        QSettings.setDefaultFormat(QSettings.Format.NativeFormat)
        win._dirty=False;win.close();app.processEvents()


def test_env_variable_wins_over_native_and_remembered_in_the_real_candidate_order(comparison, monkeypatch, tmp_path):
    pytest.importorskip('PySide6')
    app,win,notices,titled,folder,QSettings=_real_settings_window(comparison,monkeypatch,tmp_path)
    from anymarine.qtapp.mainwindow import MainWindow
    seen=[]
    try:
        env_ref=titled('From the environment','env.json')
        remembered=titled('Remembered older','remembered.json')
        (folder/'reference_comparison.json').write_bytes(titled('Native refined lid','n.json').read_bytes())
        QSettings('ANYmarine','ANYmarine').setValue(MainWindow.L01_SETTING,str(remembered))
        assert win._l01_reference_candidates()==[remembered]                  # no env: only the remembered setting
        monkeypatch.setenv('ANYMARINE_L01_REFERENCE_COMPARISON',str(env_ref))
        assert win._l01_reference_candidates()==[env_ref,remembered]          # env first, then the remembered one
        assert win._l01_native_dir() is None
        win.load_l01_reference_example()
        assert win._rao.reference_view.data['title']=='From the environment'
        monkeypatch.setattr('anymarine.l01_rao.load_inputs',lambda *a:seen.append(a[0]) or (_ for _ in ()).throw(ValueError('stop')))
        win.load_l01_study_example()
        assert seen and seen[-1]==env_ref                                    # the study example follows the same order
        monkeypatch.delenv('ANYMARINE_L01_REFERENCE_COMPARISON')              # env gone: native beats the remembered one
        win.load_l01_reference_example()
        assert win._rao.reference_view.data['title']=='Native refined lid'
        assert not win._is_l01_native(QSettings('ANYmarine','ANYmarine').value(MainWindow.L01_SETTING,''))
    finally:
        QSettings.setDefaultFormat(QSettings.Format.NativeFormat)
        win._dirty=False;win.close();app.processEvents()


def _matching_extraction(comparison,monkeypatch,tmp_path):
    """Synthetic extraction whose vessel matches the fixture, so the load reaches the coefficient step."""
    body=reference.load(comparison)['body']
    raw=dict(body=dict(mass_kg=body['mass_kg'],centre_of_mass_m=body['centre_of_mass_m'],
                       inertia_matrix_si=(np.eye(6)).tolist(),restoring_matrix_si=np.eye(6).tolist(),
                       external_damping_si=np.zeros((6,6)).tolist(),external_stiffness_si=np.zeros((6,6)).tolist(),
                       external_damping_origin='Body origin',external_stiffness_origin='Body origin'),
             layout=dict(dofs=list(reference.DOFS)),environment=dict(water_depth_m=100.),
             periods_s=[5.],headings_deg=[0.])
    path=tmp_path/'synthetic-mass.json';path.write_text(json.dumps(raw))
    monkeypatch.setenv('ANYMARINE_L01_MASS_EXTRACTION',str(path))
    return path


def test_missing_packaged_coefficients_degrade_to_a_typed_message(comparison, monkeypatch, tmp_path):
    pytest.importorskip('PySide6')
    app,win,notices,titled,folder,QSettings=_real_settings_window(comparison,monkeypatch,tmp_path)
    from anymarine.qtapp.mainwindow import MainWindow
    try:
        _matching_extraction(comparison,monkeypatch,tmp_path)
        (folder/'reference_comparison.json').write_bytes(comparison.read_bytes())
        missing=tmp_path/'absent'/'coefficients.npz'
        monkeypatch.setattr(MainWindow,'L01_NATIVE_COEFFICIENTS',missing)
        win.load_l01_study_example()                       # no crash; the example loads and says why no RAO run
        log=win._diagnostics.toPlainText()
        assert 'L01 RAO inputs unavailable' in log
        assert 'mass/CG does not match' not in log          # the refusal is about the coefficients, not the vessel
        assert 'absent' in win._l01_rao_problem and 'coefficients.npz' in win._l01_rao_problem
        assert win._l01_rao_inputs is None
        assert not any(k=='warning' for k,_ in notices)     # a typed log message, not a refusal dialog
    finally:
        QSettings.setDefaultFormat(QSettings.Format.NativeFormat)
        win._dirty=False;win.close();app.processEvents()


@pytest.mark.parametrize('text',['[]','"x"','null','3'])
def test_non_object_binding_sidecar_is_a_typed_message_not_a_crash(comparison, monkeypatch, tmp_path, text):
    pytest.importorskip('PySide6')
    app,win,notices,titled,folder,QSettings=_real_settings_window(comparison,monkeypatch,tmp_path)
    from anymarine.qtapp.mainwindow import MainWindow
    try:
        _matching_extraction(comparison,monkeypatch,tmp_path)
        (folder/'reference_comparison.json').write_bytes(comparison.read_bytes())
        coefficients=tmp_path/'c.npz';coefficients.write_bytes(b'not read before the binding is refused')
        coefficients.with_suffix('.binding.json').write_text(text)
        monkeypatch.setenv('ANYMARINE_L01_COEFFICIENTS',str(coefficients))
        win.load_l01_study_example()
        assert 'L01 RAO inputs unavailable' in win._diagnostics.toPlainText()
        assert 'coefficient binding' in win._l01_rao_problem and win._l01_rao_inputs is None
    finally:
        QSettings.setDefaultFormat(QSettings.Format.NativeFormat)
        win._dirty=False;win.close();app.processEvents()


@pytest.mark.parametrize('text',['[]','"x"','3.5','null'])
def test_mass_extraction_non_object_is_a_typed_refusal(comparison,tmp_path,text):
    path=tmp_path/'mass.json';path.write_text(text)
    with pytest.raises(ValueError):
        l01_mass_properties(path,reference.load(comparison)['body'])


@pytest.mark.parametrize('body',['[]','null','"x"','{"mass_kg":null}'])
def test_mass_extraction_body_schema_is_a_typed_refusal(comparison,tmp_path,body):
    path=tmp_path/'mass.json';path.write_text('{"body":'+body+'}')
    with pytest.raises(ValueError):
        l01_mass_properties(path,reference.load(comparison)['body'])


def _mass_file(tmp_path, mutate):
    m=1000.;cg=np.array([1.,0.,-1.])
    skew=np.array(((0.,-cg[2],cg[1]),(cg[2],0.,-cg[0]),(-cg[1],cg[0],0.)))
    matrix=np.zeros((6,6));matrix[:3,:3]=m*np.eye(3);matrix[:3,3:]=-m*skew;matrix[3:,:3]=m*skew
    matrix[3:,3:]=100.*np.eye(3)+m*((cg@cg)*np.eye(3)-np.outer(cg,cg))
    body=dict(mass_kg=m,centre_of_mass_m=cg.tolist(),inertia_matrix_si=matrix.tolist())
    path=tmp_path/'ok.json';path.write_text(json.dumps(dict(body=body)))
    l01_mass_properties(path,dict(mass_kg=m,centre_of_mass_m=cg.tolist()))     # the unmutated file is valid
    mutate(body)
    path=tmp_path/'m.json';path.write_text(json.dumps(dict(body=body)));return path


@pytest.mark.parametrize('mutate',[
    lambda b:b.update(centre_of_mass_m=['1.0','0.0','-1.0']),lambda b:b.update(centre_of_mass_m=[True,False,True]),
    lambda b:b.update(centre_of_mass_m=[1.,0.]),lambda b:b.update(centre_of_mass_m=[1.,0.,1e999]),
    lambda b:b.update(mass_kg='1000'),lambda b:b.update(mass_kg=True),lambda b:b.update(mass_kg=0),
    lambda b:b.update(mass_kg=-1000.),lambda b:b.update(mass_kg=1e999),
    lambda b:b.update(inertia_matrix_si=[['1']*6]*6),lambda b:b.update(inertia_matrix_si=[[True]*6]*6)])
def test_mass_loader_numeric_fields_are_strict_and_typed(comparison,tmp_path,mutate):
    with pytest.raises(ValueError):
        l01_mass_properties(_mass_file(tmp_path,mutate),reference.load(comparison)['body'])


def test_residual_type_errors_become_the_unavailable_inputs_message(comparison,monkeypatch,tmp_path):
    pytest.importorskip('PySide6')
    app,win,notices,titled,folder,QSettings=_real_settings_window(comparison,monkeypatch,tmp_path)
    try:
        _matching_extraction(comparison,monkeypatch,tmp_path)
        (folder/'reference_comparison.json').write_bytes(comparison.read_bytes())
        def boom(*args): raise TypeError('residual')
        monkeypatch.setattr('anymarine.l01_rao.load_inputs',boom)
        win.load_l01_study_example()
        assert 'L01 RAO inputs unavailable' in win._diagnostics.toPlainText() and win._l01_rao_problem
        monkeypatch.setattr('anymarine.study_examples.l01_mass_properties',boom)
        win.load_l01_study_example()
        assert any(k=='warning' and 'L01 study refused' in n[0] for k,n in notices)
    finally:
        QSettings.setDefaultFormat(QSettings.Format.NativeFormat)
        win._dirty=False;win.close();app.processEvents()
