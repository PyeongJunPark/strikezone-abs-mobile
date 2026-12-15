"""Local offline video pipeline. Model paths and annotations are caller supplied."""
from copy import deepcopy
import json
import math
import subprocess
from pathlib import Path
import cv2
import numpy as np
from strikezone.pose.detector import PoseDetector
from strikezone.pose.selector import BatterSelector
from strikezone.pose.zone import analyze, valid_box
from strikezone.ball.manual_pitch import track_manual_pitch
from strikezone.ball.masking import measure_ball_mask
from strikezone.ball.blur_size import perpendicular_width
from strikezone.ball.track_filter import filter_track
from strikezone.ball.learned_trajectory import Config as LinkConfig
from strikezone.judgment.receiver_reference import distance_box, prioritized_reference_call
from strikezone.judgment.pose_session import PoseZoneSession
from strikezone.plate.homography import fit_plate, summary as plate_summary

# One pitch per clip. Allow the entire 4.5 s phone buffer plus recording slack.
FIRST_FRAME_SECONDS = 6
RECENT_BALL_SECONDS = 2.5

PLATE_REASONS={'invalid_points':'꼭짓점 좌표 형식이 잘못되었습니다.','point_outside_image':'꼭짓점이 영상 밖에 있습니다.',
               'front_corners_reversed':'앞변 왼쪽 점을 먼저 찍으세요.','front_edge_too_small':'홈플레이트 앞변이 너무 작습니다.',
               'not_convex_or_wrong_order':'꼭짓점 순서가 잘못되었습니다. 앞왼쪽→앞오른쪽→오른쪽 어깨→뒤 꼭짓점→왼쪽 어깨 순으로 찍으세요.',
               'degenerate_geometry':'꼭짓점이 한 줄에 놓여 있습니다.','plate_plane_crosses_horizon':'홈플레이트 평면을 계산할 수 없습니다.',
               'shape_not_plate_like':'찍은 모양이 홈플레이트와 맞지 않습니다. 꼭짓점을 다시 확인하세요.'}


def resolve_plate(config, meta):
    """Optional 4~5 corner calibration. The front edge replaces plate_points."""
    corners=config.get('plate_corners')
    if corners is None:return None
    if not isinstance(corners,list):raise ValueError(PLATE_REASONS['invalid_points'])
    calibration=fit_plate(corners,(meta['width'],meta['height']))
    if calibration['status']!='ok':
        raise ValueError(PLATE_REASONS.get(calibration['reason'],'홈플레이트 꼭짓점 오류: '+str(calibration['reason'])))
    config['plate_points']=[list(p) for p in calibration['front_edge_xy']]
    return calibration


def metadata(path):
    cap=cv2.VideoCapture(str(path))
    result=dict(width=int(cap.get(3)),height=int(cap.get(4)),fps=cap.get(5),frames=int(cap.get(7)))
    cap.release()
    if min(result.values())<=0 or not all(math.isfinite(v) for v in result.values()):
        raise ValueError('영상을 읽을 수 없습니다.')
    return result


def read_video_frames(path, start, stop):
    """Use decode order as the frame index; random seek can shift phone clips."""
    if start < 0 or stop <= start:raise ValueError('Invalid frame interval')
    cap=cv2.VideoCapture(str(path));images={}
    try:
        for f in range(stop):
            if not cap.grab():raise ValueError(f'프레임 {f} 읽기 실패')
            if f>=start:
                ok,im=cap.retrieve()
                if not ok:raise ValueError(f'프레임 {f} 디코딩 실패')
                images[f]=im
    finally:cap.release()
    return images


def selected_overlay_frame(position):
    """Never draw a selected position before its actual/estimated frame time."""
    return math.ceil(position['frame_index']) if position else None


def validate_config(config, meta):
    w,h,n=meta['width'],meta['height'],meta['frames']
    points=config.get('plate_points')
    if not isinstance(points,list) or len(points)!=2 or any(len(p)!=2 or not all(type(x) in (int,float) and math.isfinite(x) for x in p) or not(0<=p[0]<w and 0<=p[1]<h) for p in points):
        raise ValueError('홈플레이트 좌우 두 점을 지정하세요.')
    if abs(points[0][0]-points[1][0])<5:raise ValueError('홈플레이트 폭이 너무 작습니다.')
    f=config.get('trigger_frame')
    first_frame = config.get('trigger_source') == 'first_frame'
    if type(f) is not int or not (0 <= f < n-2) or first_frame != (f == 0):
        raise ValueError('영상 안의 투구 시작 프레임을 선택하세요.')
    ref=config.get('reference_frame')
    if ref is not None and (type(ref) is not int or not max(0,f-round(5*meta['fps']))<=ref<f):raise ValueError('준비 자세 기준은 투구 시작 전 5초 이내 프레임으로 선택하세요.')
    for key in ('batter_roi','pitcher_roi'):
        if config.get(key) is not None and not valid_box(config[key],w,h):raise ValueError(f'{key} 범위 오류')
    height=config.get('manual_height')
    if height is not None and (len(height)!=2 or not all(type(v) in (int,float) and math.isfinite(v) for v in height) or not 0<=height[0]<height[1]<h):raise ValueError('수동 존 높이 범위 오류')
    fallback=config.get('fallback_height')
    if fallback is not None and (len(fallback)!=2 or not all(type(v) in (int,float) and math.isfinite(v) for v in fallback) or not 0<=fallback[0]<fallback[1]<h):raise ValueError('대체 존 높이 범위 오류')


def plate_geometry(points):
    left, right = sorted(points, key=lambda p: p[0])
    return left[0], right[0], (left[1] + right[1]) / 2


def input_crops(w, h, plate):
    """Share the exact inference geometry between startup and a real pitch."""
    left, right, py = plate
    pw = right - left
    ball_top = max(0, int(py - 16 * pw)) if h > w else 0
    pose = (max(0, int(left - 5 * pw)), max(0, int(py - 12 * pw)),
            min(w, int(right + 5 * pw)), min(h, int(py + 2 * pw)))
    return ball_top, pose


def recent_arrival(result, first, stop):
    """Only finish early for a supported incoming flight, away from the cut."""
    if result.get('decision_source') != 'observed_arrival' or result.get('preview') not in (
            'STRIKE_ESTIMATE', 'BALL_ESTIMATE'):
        return False
    pos = result.get('position') or {}
    event = result.get('event') or {}
    region = result.get('receiver_region')
    if (not region or pos.get('source') not in ('observed', 'interpolated')
            or not first <= pos['frame_index'] <= event.get('confirmed_at', -1) < stop
            or distance_box(pos['center_xy'], region) > 0
            or result['track_filter'].get('continuity_loss')):
        return False
    points = [p for p in result['track'] if p.get('observed', True)
              and not p.get('source_frame_repeated') and p['frame_index'] <= pos['frame_index']]
    # Near the cut an earlier observation could still link into this track.
    # A ball seen only at the receiver could instead be a return throw.
    return (len(points) >= 5
            and result['input_track'][0]['frame_index'] - first > LinkConfig.max_gap
            and distance_box(points[0]['center_xy'], region) > 0)


class VideoPipeline:
    def __init__(self, pose_model, ball_model, ffmpeg, device='cpu'):
        self.desktop = None
        from ultralytics import YOLO
        self.pose=PoseDetector(pose_model,device,960)
        self.ball=YOLO(str(ball_model));self.device=device;self.ffmpeg=str(ffmpeg)

    @classmethod
    def for_desktop(cls, engine, ffmpeg):
        pipeline = cls.__new__(cls)
        pipeline.desktop = engine
        pipeline.ffmpeg = str(ffmpeg)
        return pipeline

    def ball_boxes(self, frames):
        if self.desktop is not None:
            yield from self.desktop.detect_balls(frames)
            return
        predictions = self.ball.predict(frames, imgsz=1280, conf=.08, classes=[2], device=self.device, verbose=False)
        for pred in predictions:
            yield zip(pred.boxes.xyxy.cpu().tolist(), pred.boxes.conf.cpu().tolist())

    def detect_flight(self, images, trigger, stop, meta, config, plate, zone_top, progress,
                      *, suffix=None, label='공 검출'):
        w,h,fps=meta['width'],meta['height'],meta['fps']
        left,right,py=plate
        pw=right-left
        detections=[]
        # Remove mostly empty sky in portrait clips. Restore original coordinates.
        ball_top, _ = input_crops(w, h, plate)
        for begin in range(trigger,stop,8):
            inds=list(range(begin,min(stop,begin+8)))
            predictions=self.ball_boxes([images[f][ball_top:] for f in inds])
            for f,pred in zip(inds,predictions):
                candidates=[]
                for box,conf in pred:
                    l,t,r,b=box
                    t+=ball_top;b+=ball_top;box=[l,t,r,b]
                    if max(r-l,b-t)<=max(w,h)*.08:
                        candidates.append(dict(center_xy=[(l+r)/2,(t+b)/2],bbox_xyxy=box,confidence=conf))
                detections.append(dict(frame_index=f,candidates=candidates))
            progress(f'{label} {min(stop,begin+8)-trigger}/{stop-trigger}')
        if suffix:
            detections.extend(suffix)
        pitcher=config.get('pitcher_roi') or [0,0,w,h]
        region=[left-pw,zone_top-pw,right+pw,py+pw]
        first=config.get('trigger_source')=='first_frame'
        flight=track_manual_pitch(detections,trigger,pitcher,region,fps,w,
                                  acquisition_seconds=FIRST_FRAME_SECONDS if first else 3,
                                  window_seconds=FIRST_FRAME_SECONDS if first else 4,defer_endpoint=True)
        return flight['track'],detections

    def run(self, source, config, output, progress=lambda value:None, cached_track=None, cached_detections=None, *, on_decision=None):
        source=Path(source);output=Path(output);output.mkdir(parents=True,exist_ok=True)
        meta=metadata(source);calibration=resolve_plate(config,meta);validate_config(config,meta)
        (output/'config.json').write_text(json.dumps(config,indent=2),encoding='utf8')
        fps=meta['fps'];trigger=config['trigger_frame']
        first=config.get('trigger_source')=='first_frame'
        start=max(0,trigger-round(2*fps));stop=min(meta['frames'],trigger+round((FIRST_FRAME_SECONDS if first else 4)*fps))
        if config.get('reference_frame') is not None:start=min(start,config['reference_frame'])
        images=read_video_frames(source,start,stop)
        points=sorted(config['plate_points'],key=lambda p:p[0])
        plate = plate_geometry(points)
        left, right, py = plate
        pose_cache = {}
        mode = 'full'
        result = None
        track, detections = [], []
        if cached_track is not None:
            mode = 'cached'
            track=[p for p in cached_track if trigger<=p['frame_index']<stop]
            detections=cached_detections or []
        elif first:
            # Space ends a live buffer near the catch. Uploads have no such timing guarantee.
            buffered = self.desktop is not None and (config.get('source') == 'phone' or 'practice' in config)
            cut = max(trigger, stop - max(1, round(RECENT_BALL_SECONDS * fps))) if buffered else trigger
            rough_top = py - 3 * (right - left)
            track, detections = self.detect_flight(
                images, cut, stop, meta, config, plate, rough_top, progress,
                label='최근 2.5초 공 검출' if cut > trigger else '공 검출')
            if cut > trigger:
                if track:
                    result, _ = self._evaluate(images, meta, config, start, stop, plate, track,
                                               detections, pose_cache, progress)
                if result and recent_arrival(result, cut, stop):
                    mode = 'recent'
                else:
                    mode = 'expanded'
                    progress('궤적 확인을 위해 앞 구간을 추가 분석해요.')
                    track, detections = self.detect_flight(
                        images, trigger, cut, meta, config, plate, rough_top, progress,
                        suffix=detections, label='앞 구간 공 검출')
                    result = None
        if result is None:
            result, detections = self._evaluate(images, meta, config, start, stop, plate, track,
                                                detections, pose_cache, progress,
                                                detect_after_pose=not first and cached_track is None)
        result['ball_search'] = dict(mode=mode, detected_frames=len(detections) if mode != 'cached' else 0,
                                     first_frame=detections[0]['frame_index'] if detections else None)
        result['plate_calibration']=plate_summary(calibration) if calibration else None
        result['track_source']='cached_reviewed_track' if cached_track is not None else 'fresh_model_detection'
        if self.desktop is not None:
            result['inference'] = self.desktop.status()
        if on_decision is not None:
            on_decision(result)
        (output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
        (output/'detections.json').write_text(json.dumps(detections),encoding='utf8')
        self.render(images,result['pose_frames'],result['zone_frames'],result['track'],result,points,output,progress,calibration)
        return result

    def _evaluate(self, images, meta, config, start, stop, plate, track, detections, pose_cache,
                  progress, *, detect_after_pose=False):
        """Rebuild stance state if the expanded track changes the time of approach."""
        w,h,fps=meta['width'],meta['height'],meta['fps']
        trigger=config['trigger_frame']
        first=config.get('trigger_source')=='first_frame'
        left, right, py = plate
        pw = right - left
        _, crop = input_crops(w, h, plate)
        selector = BatterSelector()
        session = PoseZoneSession(
            [left, right], fps, config.get('manual_height'), relaxed=True,
            fallback_height=config.get('fallback_height'),
            estimate_from_plate_y=py if first and self.desktop is not None else None)
        sizes=[]
        pose_end=trigger
        freeze_reason='pitch_start'
        if first:
            # Sample posture from F0 and look for the last stable stance until
            # sustained motion or the ball's closest approach, whichever comes first.
            pose_end=stop-1
            freeze_reason='clip_end'
            if track:
                target=((left+right)/2,py-1.5*pw)
                closest=min(track,key=lambda p:math.dist(p['center_xy'],target))
                pose_end=max(1,closest['frame_index'])
                freeze_reason='ball_approach'
            if config.get('manual_height') is not None:pose_end=1
        poses={};states={};sample_every=max(1,round(fps/10))
        for f in range(start,stop):
            if f==pose_end and not session.frozen:session.freeze(f,reason=freeze_reason)
            if f<pose_end and not session.frozen and ((f-start)%sample_every==0 or f==config.get('reference_frame')) and config.get('manual_height') is None:
                x,y,r,b=crop
                frame = images[f][y:b,x:r]
                if f not in pose_cache:
                    pose_cache[f] = self.desktop.detect('pose', frame) if self.desktop is not None else self.pose.predict(frame)
                people = deepcopy(pose_cache[f])  # Coordinate restoration mutates the model output.
                restored=[]
                for person in people:
                    bb=person['bbox_xyxy'];person['bbox_xyxy']=[bb[0]+x,bb[1]+y,bb[2]+x,bb[3]+y]
                    for k in person['keypoints'].values():k['xy']=[k['xy'][0]+x,k['xy'][1]+y]
                    bb=person['bbox_xyxy']
                    if abs((bb[0]+bb[2])/2-(left+right)/2)<=4*pw and abs(bb[3]-py)<=3*pw:
                        restored.append(person)
                selected=selector.select(restored,f,w,h,config.get('batter_roi'),plate=[left,right,py],pitcher_roi=config.get('pitcher_roi'));candidate=selected['candidate']
                pose=analyze([candidate],candidate['bbox_xyxy'],w,h,threshold=.4) if candidate else dict(status='missing',reason=selected['reason'],keypoints={})
                if candidate:pose['motion_keypoints']=candidate['keypoints']
                poses[f]=dict(pose=pose,selection=selected)
                session.update(f,pose,selected['batter_id'],explicit_reference=f==config.get('reference_frame'))
                if first and session.lock_reason=='sustained_pose_motion':
                    session.freeze(f)
            elif f<pose_end and config.get('manual_height') is not None:
                session.update(f,{},None)
            states[f]=session.snapshot()
            if (f-start)%max(1,round(fps))==0:progress(f'타자 자세 분석 {f-start}/{stop-start}')
        final_state = session.snapshot()
        zone = final_state['zone']
        if final_state['height_source'] == 'plate_estimate':
            # Static geometry applies from frame zero, including the poster before pose freeze.
            states = {f: final_state for f in states}
        if zone is None:
            result=dict(preview='UNJUDGEABLE',reason='missing_stable_stance',position=None,decision_source='unavailable',zone=None,confidence='low',confirmed_plate_crossing=False)
        else:
            if detect_after_pose:
                track,detections=self.detect_flight(images,trigger,stop,meta,config,(left,right,py),zone[1],progress)
            original_track=track
            for i,p in enumerate(track):
                f=p['frame_index'];x,y=map(round,p['center_xy']);patch=images[f][y-32:y+32,x-32:x+32];size=None;size_reason='invalid_patch_or_missing_box'
                if patch.shape==(64,64,3) and p.get('bbox_xyxy'):
                    ns=[images[k][y-32:y+32,x-32:x+32] for k in (f-6,f-3,f+3,f+6) if k in images]
                    if len(ns)>=2:
                        l,t,r,b=p['bbox_xyxy'];m=measure_ball_mask(patch,np.median(ns,axis=0).astype(np.uint8),(r-l,b-t))
                        size_reason=m['reason']
                        motion=np.array(track[min(i+1,len(track)-1)]['center_xy'])-track[max(0,i-1)]['center_xy']
                        if m['diameter_px'] is not None:
                            measurement=perpendicular_width(m['mask'],motion);size=measurement['width_px'];size_reason=measurement['reason']
                    else:size_reason='insufficient_background_frames'
                sizes.append(dict(frame=f,perpendicular_px=size,repeated=p.get('source_frame_repeated',False),reason=size_reason))
            result=prioritized_reference_call(track,zone,fps,detections=detections or None,end_frame=stop,size_rows=sizes,image_size=(w,h))
            if final_state['height_source'] == 'plate_estimate':
                result['confidence'] = 'low'
                result.setdefault('warnings', []).append('zone_estimated_from_plate_width')
            track=filter_track(original_track,fps)['track']
            result['input_track']=original_track
        result.update(zone_session=final_state,metadata=meta,trigger_frame=trigger,clip_start_frame=start,clip_end_frame=stop,
                      track=track,pose_frames=poses,zone_frames=states,
                      trigger_source=config.get('trigger_source','manual'),
                      manual_pitch_start=not first and config.get('trigger_source') != 'pitcher_motion',
                      frame_read_mode='sequential_decode',selection_mode='manual_batter_roi' if config.get('batter_roi') else 'auto_heuristic',size_measurements=sizes)
        return result, detections

    def render(self,images,poses,states,track,result,plate,output,progress,calibration=None):
        fps=result['metadata']['fps'];writer=cv2.VideoWriter(str(output/'render-temp.mp4'),cv2.VideoWriter_fourcc(*'mp4v'),fps,(1280,800))
        by={p['frame_index']:p for p in track};trail=[];last_pose=None;pose_frame=None
        excluded=set((result.get('event') or {}).get('excluded_tail_frames',[]))
        rejected={r['observation']['frame_index']:r['observation'] for r in result.get('track_filter',{}).get('rejected',[])}
        selected=result['position'];selected_frame=selected_overlay_frame(selected);poster_done=False
        for f,raw in images.items():
            im=raw.copy();state=states[f];zone=state['zone']
            if calibration:cv2.polylines(im,[np.round(calibration['corners_xy']).astype(np.int32)],True,(255,120,0),1)
            cv2.line(im,tuple(map(round,plate[0])),tuple(map(round,plate[1])),(255,200,0),3)
            if zone:cv2.rectangle(im,tuple(map(round,zone[:2])),tuple(map(round,zone[2:])),(0,255,255),2)
            if f in poses:last_pose=poses[f]['pose'];pose_frame=f
            # Never display a frozen historical skeleton as a current observation.
            if last_pose and pose_frame is not None and f-pose_frame<=max(1,round(fps/10)):
                for point in last_pose.get('keypoints',{}).values():
                    if point['confidence']>=.4:cv2.circle(im,tuple(map(round,point['xy'])),3,(255,0,255),-1)
                bb=last_pose.get('bbox_xyxy')
                if bb:cv2.rectangle(im,tuple(map(round,bb[:2])),tuple(map(round,bb[2:])),(255,0,255),2)
            if f in by:trail.append((by[f]['center_xy'],f in excluded))
            elif f in rejected:trail.append((rejected[f]['center_xy'],True))
            for xy,skip in trail:cv2.circle(im,tuple(map(round,xy)),2,(140,140,140) if skip else (0,140,0),-1)
            current=by.get(f)
            if current and f not in excluded:
                cx,cy=map(round,current['center_xy'])
                cv2.circle(im,(cx,cy),9,(0,255,0),2)
                cv2.putText(im,f'OBSERVED f{f}',(cx+12,cy-12),0,.45,(0,255,0),1)
            if selected and f==selected_frame:
                xy=selected['center_xy']
                kind=selected['source'];color=(255,255,0) if kind=='observed' else ((255,0,255) if kind in ('predicted','short_extrapolation') else (0,165,255))
                if 0<=xy[0]<im.shape[1] and 0<=xy[1]<im.shape[0]:
                    cx,cy=map(round,xy);cv2.circle(im,(cx,cy),12,color,2)
                    cv2.putText(im,kind.upper(),(cx+14,cy+20),0,.5,color,1)
            canvas=np.zeros((800,1280,3),np.uint8);h,w=im.shape[:2]
            if h>w:
                scale=min(460/w,680/h);sw,sh=round(w*scale),round(h*scale);canvas[:sh,:sw]=cv2.resize(im,(sw,sh))
                l=min(p[0] for p in plate);r=max(p[0] for p in plate);pw=r-l;py=sum(p[1] for p in plate)/2
                x0=max(0,int(l-4*pw));x1=min(w,int(r+4*pw));y0=max(0,int(py-10*pw));y1=min(h,int(py+2*pw));crop=im[y0:y1,x0:x1]
                sc=min(780/crop.shape[1],680/crop.shape[0]);cw,ch=round(crop.shape[1]*sc),round(crop.shape[0]*sc);canvas[:ch,480:480+cw]=cv2.resize(crop,(cw,ch))
            else:canvas[:680]=cv2.resize(im,(1280,680))
            labels=[f'f{f} / {f/fps:.3f}s | zone {state["phase"]} / {state["height_source"]}',
                    f'OFFLINE REFERENCE: {result["preview"]} | {result["reason"]}',
                    f'CURRENT: {"OBSERVED" if current and f not in excluded else "NO ACCEPTED OBSERVATION"} | endpoint f{selected["frame_index"] if selected else "none"} / {selected["source"] if selected else "unavailable"}',
                    'GREEN observation / dark green PAST / CYAN selected observed / MAGENTA predicted / ORANGE interpolated / GRAY excluded']
            for i,label in enumerate(labels):cv2.putText(canvas,label,(10,707+i*25),0,.52,(255,255,255),1)
            if not poster_done and ((selected and f==selected_frame) or (not selected and f==result['trigger_frame'])):
                cv2.imencode('.jpg',canvas)[1].tofile(str(output/'poster.jpg'));poster_done=True
            writer.write(canvas)
        writer.release();progress('결과 영상 인코딩')
        subprocess.run([self.ffmpeg,'-y','-loglevel','error','-i',str(output/'render-temp.mp4'),'-an','-c:v','libx264','-preset','veryfast','-crf','22','-pix_fmt','yuv420p','-movflags','+faststart',str(output/'analysis.mp4')],
                       check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        cap=cv2.VideoCapture(str(output/'analysis.mp4'));count=0
        while cap.read()[0]:count+=1
        cap.release()
        if count!=len(images):raise RuntimeError('Output frame count mismatch')
        (output/'validation.json').write_text(json.dumps(dict(decoded_frames=count,expected_frames=len(images))),encoding='utf8')
