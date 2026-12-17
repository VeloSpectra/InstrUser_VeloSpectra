"""Check final values independently from graph execution and displayed run status."""
from collections import defaultdict
import math
import statistics
from calibration import fields,items,require,number,nonempty


def same(a,b):
    if type(a) in (int,float) and type(b) in (int,float):
        return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-10)
    return type(a)==type(b) and a==b


def column(row,index):
    require(type(index) is int and index>=1,"列号从 1 开始")
    require(isinstance(row,list) and len(row)>=index,f"第 {index} 列不存在")
    return row[index-1]


def assess(run,rules,current):
    regs=run["registers"]
    readings=defaultdict(list)
    for c in run["comparisons"]:
        readings[c["id"]].append(c["display"])
    results=[]

    def compare(label,actual,expected):
        if not same(actual,expected):
            raise ValueError(f"{label} 实际 {actual!r}，预期 {expected!r}")

    def values(key):
        nonempty(key)
        require(key in regs,"找不到寄存器 "+key)
        return regs[key]

    def evaluate(rule):
        if "counts" in rule:
            fields(rule,"counts")
            counts=rule["counts"]
            require(isinstance(counts,dict) and counts,"counts 需要非空映射")
            for oid,n in counts.items():
                require(type(n) is int and n>=0,"次数需要非负整数")
                require(not any(c["id"]==oid for c in run["unchecked"]),oid+" 存在未核对的读取")
                compare(oid+" 核对次数",len(readings[oid]),n)
        elif "table" in rule:
            fields(rule,"table columns")
            rows=values(rule["table"])
            require(isinstance(rows,list) and rows,"缺少数据行")
            columns=items(rule,"columns",True)
            for j,src in enumerate(columns,1):
                if isinstance(src,str):
                    compare(src+" 与表格行数",len(readings[src]),len(rows))
                else:
                    fields(src,"product")
                    require(len(items(src,"product"))==2,"product 需要两个列号")
                for i,row in enumerate(rows):
                    require(isinstance(row,list) and len(row)==len(columns),"表格宽度不符")
                    if isinstance(src,str):
                        expected=readings[src][i]
                    else:
                        left,right=src["product"]
                        expected=number(column(row,left))*number(column(row,right))
                    compare(f"{rule['table']} 第 {i+1} 行第 {j} 列",row[j-1],expected)
        else:
            fields(rule,"register","equals fromRead mean last")
            require(len(rule)==2,"每项寄存器检查只允许一个判据")
            key=rule["register"]
            kind=next(k for k in rule if k!="register")
            ref=rule[kind]
            if kind=="equals":
                expected=ref
            elif kind=="fromRead":
                require(readings[ref],"缺少核对读数 "+ref)
                expected=readings[ref][-1]
            else:
                require(isinstance(ref,list) and len(ref)==2,"mean 或 last 指定 [表格编号,列号]")
                table=values(ref[0])
                require(isinstance(table,list) and table,"需要非空表格")
                seq=[number(column(row,ref[1])) for row in table]
                expected=statistics.mean(seq) if kind=="mean" else seq[-1]
            compare(key,values(key),expected)

    require(isinstance(rules,list) and rules,"检查规则应为非空数组")
    for index,raw in enumerate(rules,1):
        require(isinstance(raw,dict),"检查项需要 JSON 对象")
        rule=dict(raw)
        limits=rule.keys() & {"inside","outside"}
        if limits:
            require(len(limits)==1,"工况条件只能选 inside 或 outside")
            mode=next(iter(limits))
            pair=rule.pop(mode)
            require(isinstance(pair,list) and len(pair)==2 and number(pair[0])<=number(pair[1]),"电流区间无效")
            if (number(pair[0])<=current<=number(pair[1]))!=(mode=="inside"):
                continue
        try:
            evaluate(rule)
            results.append(dict(rule=index,ok=True))
        except (ValueError,KeyError,TypeError,IndexError,OverflowError) as exc:
            results.append(dict(rule=index,ok=False,message=str(exc)))
    require(results,"当前工况没有可执行的检查项")
    return results
