package app.tubesaver;

import android.app.Activity;
import android.content.*;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import android.view.*;
import android.webkit.*;
import com.yausername.ffmpeg.FFmpeg;
import com.yausername.youtubedl_android.*;
import java.io.*;
import java.net.URL;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;
import org.json.JSONObject;
import kotlin.Unit;

public class Main extends Activity {
    private static final String BASE="https://appassets.androidplatform.net/";
    private WebView web;
    private String pending;
    private boolean ready;
    private final AtomicBoolean saving=new AtomicBoolean();

    @Override public void onCreate(Bundle b){
        super.onCreate(b);
        web=new WebView(this);
        web.setBackgroundColor(0xff0b0a0d);
        web.setOnApplyWindowInsetsListener((v,i)->{
            v.setPadding(i.getSystemWindowInsetLeft(),i.getSystemWindowInsetTop(),
                         i.getSystemWindowInsetRight(),i.getSystemWindowInsetBottom());
            return i.consumeSystemWindowInsets();
        });
        setContentView(web);
        WebSettings settings=web.getSettings();
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setDomStorageEnabled(true);
        settings.setJavaScriptEnabled(true);
        web.addJavascriptInterface(new Bridge(),"TubeSaverApp");
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){return !r.getUrl().toString().startsWith(BASE+"index.html#");}
            @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest r){
                Uri uri=r.getUrl();
                String path=uri.toString();
                try{
                    if(path.equals(BASE+"index.html")||path.equals(BASE+"icon-192.png")){
                        WebResourceResponse response=new WebResourceResponse(
                            path.endsWith(".png")?"image/png":"text/html","UTF-8",
                            getAssets().open(uri.getLastPathSegment()));
                        response.setResponseHeaders(java.util.Collections.singletonMap("Content-Security-Policy",
                            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' https://i.ytimg.com; frame-src 'none'; base-uri 'none'"));
                        return response;
                    }
                }catch(IOException ignored){}
                if(!r.isForMainFrame() && "https".equals(uri.getScheme()) &&
                   ("i.ytimg.com".equals(uri.getHost())||"fonts.googleapis.com".equals(uri.getHost())||
                    "fonts.gstatic.com".equals(uri.getHost())))return null;
                return new WebResourceResponse("text/plain","UTF-8",null);
            }
            @Override public void onPageFinished(WebView v,String url){ready=true;deliver();}
        });
        accept(getIntent());
        web.loadUrl(BASE+"index.html");
    }
    @Override protected void onNewIntent(Intent i){super.onNewIntent(i);accept(i);}
    private void accept(Intent i){
        if(Intent.ACTION_SEND.equals(i.getAction()))pending=i.getStringExtra(Intent.EXTRA_TEXT);
        if(Intent.ACTION_VIEW.equals(i.getAction())&&i.getData()!=null&&i.getData().isHierarchical()){
            Uri u=i.getData();
            String id=u.getLastPathSegment();
            if(id==null||!id.matches("[A-Za-z0-9_-]{11}"))return;
            String url="https://www.youtube.com/watch?v="+id;
            pending=url;
            try{
                String s=u.getQueryParameter("settings");
                JSONObject o=new JSONObject(s==null?"{}":s);
                if(s==null){
                    int mode=Integer.parseInt(u.getQueryParameter("mode"));
                    o.put("k",mode>=4?"music":"video");
                    o.put("q",new String[]{"720","1080","480","2160","720","720"}[mode]);
                    o.put("af",mode==5?"m4a":"mp3");
                }
                pending=o.put("url",url).toString();
            }catch(Exception ignored){}
        }
        deliver();
    }
    private void deliver(){
        if(!ready||pending==null)return;
        if(pending.length()<8192)web.evaluateJavascript("window.tubeShare("+JSONObject.quote(pending)+")",null);
        pending=null;
    }
    private void report(String s,int pct,boolean done){
        runOnUiThread(()->{
            if(isDestroyed())return;
            if(done)getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            web.evaluateJavascript("window.tubeProgress("+JSONObject.quote(s)+","+pct+","+done+")",null);
        });
    }
    private class Bridge {
        @JavascriptInterface public void save(String id,String json){
            if(!saving.compareAndSet(false,true))return;
            runOnUiThread(()->getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON));
            new Thread(()->download(id,json)).start();
        }
    }
    private static String option(JSONObject o,String key,String allowed)throws Exception{
        String value=o.getString(key);
        if(!value.matches(allowed))throw new IllegalArgumentException(key);
        return value;
    }
    private void download(String id,String json){
        File tmp=new File(getCacheDir(),UUID.randomUUID().toString());
        try{
            if(!id.matches("[A-Za-z0-9_-]{11}")||!tmp.mkdir())throw new IOException();
            JSONObject o=new JSONObject(json);
            String kind=option(o,"k","image|music|video|short");
            File result;
            String mime;
            if(kind.equals("image")){
                String size=option(o,"img","maxresdefault|sddefault|hqdefault|mqdefault|oardefault|hq[123]");
                result=new File(tmp,id+" "+size+".jpg");
                try(InputStream in=new URL("https://i.ytimg.com/vi/"+id+"/"+size+".jpg").openStream();
                    OutputStream out=new FileOutputStream(result)){
                    byte[] buf=new byte[8192];int n;
                    while((n=in.read(buf))!=-1)out.write(buf,0,n);
                }
                mime="image/jpeg";
            }else{
                YoutubeDL dl=YoutubeDL.INSTANCE;
                dl.init(getApplicationContext());FFmpeg.INSTANCE.init(getApplicationContext());
                YoutubeDLRequest r=new YoutubeDLRequest("https://www.youtube.com/watch?v="+id);
                r.addOption("--no-playlist");r.addOption("--no-mtime");r.addOption("--newline");
                r.addOption("-o",new File(tmp,"%(title).100B [%(id)s].%(ext)s").getPath());
                String ext;
                if(kind.equals("music")){
                    ext=option(o,"af","mp3|m4a|opus|wav");
                    mime=ext.equals("mp3")?"audio/mpeg":ext.equals("m4a")?"audio/mp4":"audio/"+ext;
                    r.addOption("-x");r.addOption("--audio-format",ext);
                    if(ext.equals("mp3"))r.addOption("--audio-quality",option(o,"br","128|192|320")+"K");
                    if("yes".equals(o.optString("art"))){
                        r.addOption("--embed-metadata");
                        if(!ext.equals("wav"))r.addOption("--embed-thumbnail");
                    }
                }else{
                    ext=option(o,"fmt","mp4|webm|mkv");
                    mime=ext.equals("mkv")?"video/x-matroska":"video/"+ext;
                    String q=option(o,"q","best|2160|1440|1080|720|480|360|144");
                    boolean silent="off".equals(o.optString("snd")),webm=ext.equals("webm");
                    r.addOption("-f",webm?(silent?"bv[ext=webm]":"bv[ext=webm]+ba[ext=webm]"):(silent?"bv":"bv*+ba/b"));
                    r.addOption("-S",(q.equals("best")?"res":"res:"+q)+(webm?",fps,vcodec:vp9":",fps,vcodec:h264,acodec:aac"));
                    if(!silent)r.addOption("--merge-output-format",ext);
                    if(!webm)r.addOption("--remux-video",ext);
                    String sub=option(o,"sub","none|en|hi|bn");
                    if(!sub.equals("none")){
                        r.addOption("--write-subs");r.addOption("--write-auto-subs");
                        r.addOption("--sub-langs",sub);r.addOption("--embed-subs");
                    }
                }
                String time="([0-9]{1,4}(:[0-9]{2}){0,2})?";
                String start=option(o,"from",time),end=option(o,"to",time);
                if(!start.isEmpty()||!end.isEmpty()){
                    r.addOption("--download-sections","*"+(start.isEmpty()?"0":start)+"-"+(end.isEmpty()?"inf":end));
                    r.addOption("--force-keyframes-at-cuts");
                }
                dl.execute(r,null,(pct,eta,line)->{
                    if(pct>=0)report("Downloading  "+Math.round(pct)+"%",Math.round(pct),false);
                    return Unit.INSTANCE;
                });
                File[] files=tmp.listFiles(f->f.getName().endsWith("."+ext)&&f.length()>0);
                if(files==null||files.length!=1)throw new IOException();
                result=files[0];
            }
            publish(result,mime);
            report("Saved in Downloads / TubeSaver • "+result.getName(),100,true);
        }catch(Exception e){
            report(String.valueOf(e.getMessage()).contains("403")?"YouTube refused this download. Try later.":"Could not save this selection. Check your connection or try another format.",0,true);
        }finally{
            File[] files=tmp.listFiles();if(files!=null)for(File f:files)f.delete();tmp.delete();
            saving.set(false);
        }
    }
    private void publish(File f,String mime)throws IOException{
        ContentResolver cr=getContentResolver();
        ContentValues values=new ContentValues();
        values.put(MediaStore.Downloads.DISPLAY_NAME,f.getName());
        values.put(MediaStore.Downloads.MIME_TYPE,mime);
        values.put(MediaStore.Downloads.RELATIVE_PATH,"Download/TubeSaver");
        values.put(MediaStore.Downloads.IS_PENDING,1);
        Uri uri=cr.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI,values);
        if(uri==null)throw new IOException("Downloads unavailable");
        try{
            try(InputStream in=new FileInputStream(f);OutputStream out=cr.openOutputStream(uri)){
                byte[] buf=new byte[65536];int n;
                while((n=in.read(buf))!=-1)out.write(buf,0,n);
            }
            values.clear();values.put(MediaStore.Downloads.IS_PENDING,0);
            if(cr.update(uri,values,null,null)!=1)throw new IOException("Unable to save");
        }catch(Exception e){cr.delete(uri,null,null);throw e;}
    }
}
