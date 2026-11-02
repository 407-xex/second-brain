"""Independent graph tab, synchronized through persisted conversation activity."""
import streamlit as st

from graph_view import render_graph


def active_graph(graph, sources):
    active = {s.get('node_id') for s in sources}
    selected = {n['id'] for n in graph['nodes']
                if n['id'] in active or active.intersection(n.get('parents', []))}
    selected.update(e['source'] for e in graph['edges']
                    if e.get('kind') == 'contains' and e['target'] in active)
    return {**graph, 'nodes':[n for n in graph['nodes'] if n['id'] in selected],
            'edges':[e for e in graph['edges'] if e['source'] in selected and e['target'] in selected]}


def show_graph_window(conversations, identifier, load_graph):
    st.markdown('### 기억 그래프')
    conversation = conversations.load(identifier)
    if conversation is None:
        st.info('연결된 대화가 없거나 삭제되었습니다.')
        return
    dataset = st.radio('그래프 자료', ['projects', 'study', 'active'], horizontal=True,
                       index=2, key='integrated_graph_dataset',
                       format_func=lambda value: {'active':'현재 활성 노드', 'projects':'프로젝트(RAG)',
                                                  'study':'학습 자료'}[value])
    if st.button('그래프 데이터 새로고침'):
        load_graph.clear()

    @st.fragment(run_every='2s')
    def live_graph():
        current = conversations.load(identifier)
        if current is None:
            st.info('대화가 삭제되었습니다.')
            return
        st.caption('연결된 대화 · '+current['title'])
        activity = conversations.graph_state(identifier)
        previous = next((m for m in reversed(current['messages']) if m['role']=='assistant'), {})
        sources = activity['sources'] if activity else previous.get('sources', [])
        phase = activity['phase'] if activity else ('done' if previous else 'idle')
        try:
            selected = dataset
            if dataset == 'active':
                if not sources:
                    st.info('현재 활성 노드가 없습니다. 질문하면 검색에 사용된 자료가 여기에 표시됩니다.')
                    return
                kinds = set('projects' if s.get('project') else s.get('kind',current['mode']) for s in sources if s.get('node_id'))
                kinds.intersection_update({'projects','study'})
                nodes, edges = {}, {}
                for kind in sorted(kinds):
                    partial = active_graph(load_graph(kind), sources)
                    nodes.update((n['id'],n) for n in partial['nodes'])
                    edges.update(((e['source'],e['target']),e) for e in partial['edges'])
                graph = {'nodes':list(nodes.values()),'edges':list(edges.values())}
            else:
                graph = load_graph(selected)
            if selected == 'projects':
                folders = {n['project']:n['label'] for n in graph['nodes'] if n.get('kind')=='project'}
                folder = st.selectbox('프로젝트 필터', [None,*folders], format_func=lambda p:folders.get(p,'모든 프로젝트'))
                if folder:
                    from project_graph_filter import filter_project_graph
                    graph = filter_project_graph(graph, folder)
            render_graph(graph, sources, phase)
            st.caption('현재 대화와 2초마다 동기화 · 강조된 노드는 답변에 전달된 자료입니다.')
        except (OSError, ValueError):
            st.warning('그래프를 불러오지 못했습니다. 서버 연결을 확인해주세요.')

    live_graph()
