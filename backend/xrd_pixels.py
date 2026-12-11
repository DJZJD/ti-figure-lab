"""Bounded dark-frame/tick refinement. No tick values or curve identity inferred."""
import colorsys
from .graph_pixels import groups


def scan_peaks(image, frame, radius=40):
    """Image-first proposals, independent of model peak coordinates or sample labels.

    Bounds must be the calibrated plot frame. Text and overlapping traces can
    still create false positives; IDs identify candidates, never phase identity.
    """
    if image.width*image.height>5000000:
        raise ValueError('Image too large for candidate scan.')
    x0,y0,x1,y1=map(int,frame)
    if not (0<=x0<x1<=image.width and 0<=y0<y1<=image.height):
        raise ValueError('Invalid plot frame.')
    if not 20<=radius<=80:raise ValueError('Radius must be 20–80 pixels.')
    from statistics import median
    rgb=image.convert('RGB');px=rgb.load();masks={}
    # Long connected strokes distinguish traces from disconnected text glyphs.
    # No fixed author color; touching annotations remain an explicit limitation.
    from PIL import ImageFilter
    # A local robust background avoids treating a publisher's gradient as ink.
    background=rgb.filter(ImageFilter.MedianFilter(25)).load()
    def color_group(pixel):
        red,green,blue=(value/255 for value in pixel)
        if max(pixel)-min(pixel)<20:
            return 'neutral'
        hue,saturation,_=colorsys.rgb_to_hsv(red,green,blue)
        if saturation<0.12:
            return 'neutral'
        return f'hue-{int(hue*16)%16}'

    for x in range(x0+8,x1-8):
        for y in range(y0+8,y1-8):
            if sum((px[x,y][k]-background[x,y][k])**2 for k in range(3))>65**2:
                masks.setdefault(color_group(px[x,y]),set()).add((x,y))
    components=[]
    for group_name,mask in masks.items():
        while mask:
            seed=mask.pop();stack=[seed];component=[seed]
            while stack:
                x,y=stack.pop();color=px[x,y]
                for dx,dy in ((-1,0),(1,0),(0,-1),(0,1),(-1,-1),(-1,1),(1,-1),(1,1)):
                    q=(x+dx,y+dy)
                    if q in mask and sum(abs(px[q][k]-color[k]) for k in range(3))<180:
                        mask.remove(q);stack.append(q);component.append(q)
            width=max(x for x,y in component)-min(x for x,y in component)
            if width>(x1-x0)*.55 or (width>=8 and len(component)>=12):
                components.append((group_name,component))
    found=[]
    components.sort(key=lambda item:median(y for x,y in item[1]))
    for trace_index,(group_name,component) in enumerate(components,1):
        columns={}
        for x,y in component:columns.setdefault(x,[]).append(y)
        top={x:min(ys) for x,ys in columns.items()}
        for x,y in sorted(top.items()):
            if not (x0+8<x<x1-8 and y0+8<y<y1-8):continue
            near=[top.get(xx) for xx in range(x-3,x+4)]
            if any(v is None for v in near) or y>min(near):continue
            left=[top[xx] for xx in range(x-12,x-3) if xx in top]
            right=[top[xx] for xx in range(x+4,x+13) if xx in top]
            if len(left)<6 or len(right)<6:continue
            rise=min(median(left)-y,median(right)-y)
            if rise<4:continue
            found.append(dict(x=x,y=y,local_rise_px=rise,kind='connected_trace_apex',
                trace_id=f'trace-{trace_index:03}',color_group=group_name))
    kept=[]
    for p in sorted(found,key=lambda p:-p['local_rise_px']):
        if any(abs(p['x']-q['x'])<6 and abs(p['y']-q['y'])<8 for q in kept):continue
        kept.append(p)
        if len(kept)>=300:
            break
    return [dict(p,id=f'candidate-{i:03}',sample=None,review='pending')
            for i,p in enumerate(sorted(kept,key=lambda p:(p['x'],p['y'])),1)]



def refine_axis(image,read,box):
    w,h=image.size
    if w*h>5000000:raise ValueError('Image too large for local tick refinement.')
    px=image.convert('RGB').load()
    def dark(x,y):return max(px[x,y])<110
    lo=max(0,int(box.left*w/1000-.10*w));hi=min(w,int(box.right*w/1000+.10*w))
    rows=[]
    for y in range(max(0,int(box.top*h/1000-.12*h)),min(h,int(box.bottom*h/1000+.18*h))):
        spans=groups(x for x in range(lo,hi) if dark(x,y))
        if spans:
            span=max(spans,key=len)
            if len(span)>.4*w:rows.append((y,span[0],span[-1]))
    pairs=[]
    for top in rows:
        if abs(top[0]-box.top*h/1000)>.10*h:continue
        for bottom in rows:
            y0,l,r=top;y1,l1,r1=bottom
            if y1-y0<.25*h or abs(l-l1)>4 or abs(r-r1)>4:continue
            x0=round((l+l1)/2);x1=round((r+r1)/2)
            if any(sum(any(dark(xx,y) for xx in range(max(0,x-2),min(w,x+3))) for y in range(y0,y1+1))/(y1-y0+1)<.95 for x in (x0,x1)):continue
            # A baseline inside the plot is not the frame bottom if both sides continue down.
            if any(sum(any(dark(xx,y) for xx in range(max(0,x-2),min(w,x+3))) for y in range(y1+5,min(h,y1+20)))>5 for x in (x0,x1)):continue
            pairs.append((x0,y0,x1,y1))
    if not pairs:raise ValueError('No complete bounded frame found.')
    frame=min(pairs,key=lambda b:abs(b[1]-box.top*h/1000)+abs(b[3]-box.bottom*h/1000))
    x0,y0,x1,y1=frame
    tick_dark=lambda x,y:max(px[x,y])<100
    depth=max(4,round(w*.004))
    max_shift=max(12,round(w*.03))

    def refined_tick_x(side):
        if side=='above':
            rows=range(max(0,y1-depth),max(0,y1-1))
        else:
            rows=range(y1+2,min(h,y1+depth+1))
        selected=[]
        for tick in read.ticks:
            center=tick.x*w/1000
            lo=max(x0+2,round(center-max_shift))
            hi=min(x1-2,round(center+max_shift))
            scores={
                x:sum(1 for y in rows if tick_dark(x,y))
                for x in range(lo,hi+1)
            }
            spans=groups(x for x,score in scores.items() if score>0)
            candidates=[]
            for edge in (x0,x1):
                if abs(edge-center)<=max_shift:
                    candidates.append((depth*10,-abs(edge-center),float(edge)))
            for span in spans:
                if len(span)>max(4,depth):
                    continue
                score=sum(scores[x] for x in span)
                center_x=sum(span)/len(span)
                candidates.append((score,-abs(center_x-center),center_x))
            if not candidates:
                return None
            _,_,chosen=max(candidates)
            selected.append(chosen)
        if len(set(round(x,3) for x in selected))!=len(selected):
            return None
        return selected

    above=refined_tick_x('above')
    below=refined_tick_x('below')
    if above is not None:
        tick_centers=above;tick_side='above'
    elif below is not None:
        tick_centers=below;tick_side='below'
    else:
        raise ValueError(
            'No unique nearby pixel tick for each model tick '
            f'(above={above}, below={below}).'
        )
    corrected=read.model_copy(deep=True);changes=[]
    for tick,x in zip(corrected.ticks,tick_centers):
        original=tick.model_dump()
        if abs(x-original['x']*w/1000)>max_shift:
            raise ValueError('Refined tick shift exceeds the reviewed tolerance.')
        tick.x=x*1000/w;tick.y=y1*1000/h
        changes.append(dict(original=original,corrected=tick.model_dump(),shift_px=x-original['x']*w/1000))
    bounds=box.model_copy(update=dict(left=x0*1000/w,top=y0*1000/h,right=x1*1000/w,bottom=y1*1000/h))
    return corrected,bounds,dict(method='dark_frame_and_model_seeded_ticks/3',frame_pixels=frame,
        tick_side=tick_side,tick_candidates_px=[float(x0),*tick_centers,float(x1)],changes=changes,
        notice='Model values retained; only positions refined. No OCR, sample or peak validation.')


