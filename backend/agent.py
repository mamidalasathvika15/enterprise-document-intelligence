"""Deterministic bounded tool router, not an autonomous LLM agent."""
import ast, operator, re, math

OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}

def calculate(expression):
    if len(expression)>100 or not re.fullmatch(r'[0-9 .()+*/-]+',expression): raise ValueError('Use a numeric expression with +, -, *, / and parentheses.')
    try: tree=ast.parse(expression.strip(),mode='eval')
    except SyntaxError as exc: raise ValueError('Invalid arithmetic expression.') from exc
    def visit(node,depth=0):
        if depth>12: raise ValueError('Expression too complex.')
        if isinstance(node,ast.Constant) and type(node.value) in (int,float): value=node.value
        elif isinstance(node,ast.UnaryOp) and type(node.op) in (ast.UAdd,ast.USub): value=visit(node.operand,depth+1)*(1 if isinstance(node.op,ast.UAdd) else -1)
        elif isinstance(node,ast.BinOp) and type(node.op) in OPS: value=OPS[type(node.op)](visit(node.left,depth+1),visit(node.right,depth+1))
        else: raise ValueError('Unsupported operation.')
        if not math.isfinite(value) or abs(value)>1e12: raise ValueError('Number outside supported range.')
        return value
    try: return visit(tree.body)
    except (ZeroDivisionError,OverflowError) as exc: raise ValueError('Invalid arithmetic result.') from exc


def route(service,question,top_k,ids,history):
    q=question.strip(); lower=q.lower(); trace=[]
    # Only explicit arithmetic uses the calculator. Document-related arithmetic stays grounded in RAG.
    if lower.startswith('calculate:'):
        value=calculate(q.split(':',1)[1].strip())
        return dict(answer=f'Calculation result: {value:g}',sources=[],retrieved_count=0,mode=service.mode,grounding='arithmetic_only',tool='calculator',trace=['calculator'])
    if re.match(r'^(summari[sz]e|summary of)\b',lower) and ids:
        tool='summarize'
    elif re.match(r'^compare\s+(the\s+)?(selected\s+)?(documents|files|policies)\b',lower) and ids and len(set(ids))>=2:
        tool='compare'
    else: tool='search'
    trace.append(tool)
    if tool!='search':
        if service.mode!='ai': raise ValueError('Enable AI mode for document analysis.')
        result=service.analyze(tool,ids)
    else:
        result=service.ask(q,top_k,ids,history)
        # Retry only a failed retrieval with conversation removed; never lower evidence threshold.
        if result.get('retrieved_count')==0 and history:
            trace.append('search_without_history')
            result=service.ask(q,top_k,ids,[])
    return dict(result,tool=tool,trace=trace)
