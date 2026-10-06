"""Render stored analyses without calling the LLM or rereading source files."""
import hashlib
import math
from pathlib import Path


def identifier(*parts):
    return 'project:' + hashlib.sha256('\0'.join(parts).encode()).hexdigest()[:24]


def build(database):
    nodes, edges, keywords = [], [], {}
    for project in database.projects():
        name = project['name']
        root = identifier(name)
        nodes.append({'id':root,'kind':'project','label':Path(project['path']).name,'project':name,'path':project['path'],'chunks':1,
                      'evidence':project['description'],'x':0,'y':0})
        files = database.files(name)
        ids = {f['path']:identifier(name,f['path']) for f in files}
        for file in files:
            key = ids[file['path']]
            analysis = file['analysis']
            nodes.append({'id':key,'kind':'file','label':name+'/'+file['path'],'project':name,'chunks':1,
                          'important':analysis.get('important',False),'evidence':file['summary'],'x':0,'y':0})
            edges.append({'source':root,'target':key,'kind':'contains','score':1 if analysis.get('important') else .6})
            for word in analysis.get('keywords',[]):
                kid = identifier('keyword',word.casefold())
                node = keywords.setdefault(kid,{'id':kid,'kind':'keyword','label':word,'category':'주제',
                    'parents':[],'evidence':file['summary'],'evidence_by_file':{},'x':0,'y':0})
                node['parents'].append(key)
                node['evidence_by_file'][key] = file['summary']
                edges.append({'source':key,'target':kid,'kind':'contains','score':1})
            for target in analysis.get('related_files',[]):
                if target in ids and ids[target]!=key:
                    edges.append({'source':key,'target':ids[target],'kind':'similarity','score':1})
    nodes.extend(keywords.values())
    for i,node in enumerate(nodes):
        node.update(x=math.cos(i*2.399),y=math.sin(i*2.399))
    return {'nodes':nodes,'edges':edges}
