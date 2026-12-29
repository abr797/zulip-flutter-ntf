"""Small synthetic API fixture helpers, not an implementation of Zulip."""
import copy
import html
import json
import re


def subscribed(account, channel_id):
    return any(s['stream_id']==channel_id for s in account['register']['subscriptions'])


def channel_topics(account, channel_id):
    if not subscribed(account,channel_id): return None
    latest={}
    for message in account['messages']:
        if message.get('stream_id')==channel_id:
            name=message['subject']
            latest[name]=max(message['id'],latest.get(name,0))
    return sorted(({'name':name,'max_id':mid} for name,mid in latest.items()),
                  key=lambda row:row['max_id'],reverse=True)


def requested_message(account, message_id, *, raw):
    message=next((m for m in account['messages'] if m['id']==message_id),None)
    if message is None or ('stream_id' in message and not subscribed(account,message['stream_id'])):
        return None
    message=copy.deepcopy(message)
    if raw:
        # The exported fixture contains one literal HTML paragraph per source.
        paragraph=re.fullmatch(r'<p>([^<>]*)</p>',message['content'])
        if paragraph is None: raise ValueError('Unexpected fixture paragraph')
        message['content']=html.unescape(paragraph[1])
        message['content_type']='text/x-markdown'
    return message


def forward_destination(uid, form):
    # Only the explicit synthetic QA quote to one of two known destinations.
    content=form.get('content','')
    port={101:18765,102:18768}[uid]
    expected=(f'@_**QA Sender|103** [said](https://127.0.0.1:{port}/#narrow/channel/42-qa-channel/topic/qa-topic/near/{uid*100+1}):\n'
              f'```quote\nQA channel {uid}\n```')
    if content.rstrip('\n')!=expected: return None
    if form.get('type')=='direct':
        try: recipients=set(json.loads(form.get('to','[]')))
        except (ValueError,TypeError): return None
        return 'dm' if recipients in ({103},{103,uid}) else None
    if form.get('type') in {'channel','stream'} and form.get('to')=='42' and form.get('topic')=='qa-forward':
        return 'topic'
    return None
