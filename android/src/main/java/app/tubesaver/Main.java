package app.tubesaver;

import android.app.Activity;
import android.content.*;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import android.view.*;
import android.widget.*;
import com.yausername.ffmpeg.FFmpeg;
import com.yausername.youtubedl_android.*;
import java.io.*;
import java.util.*;
import java.util.regex.*;
import kotlin.Unit;

public class Main extends Activity {
    private EditText link;
    private TextView status;
    private Button save;
    private Spinner format;
    private LinearLayout column;
    private final int accent=Color.rgb(255,171,130);
    private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private TextView label(String text,int size,int color){
        TextView v=new TextView(this);
        v.setText(text); v.setTextColor(color); v.setTextSize(size);
        v.setPadding(0,dp(16),0,dp(12)); column.addView(v);
        return v;
    }
    @Override public void onCreate(Bundle b){
        super.onCreate(b);
        ScrollView scroll=new ScrollView(this);
        scroll.setBackgroundColor(Color.rgb(18,16,24));
        column=new LinearLayout(this); column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(dp(24),dp(48),dp(24),dp(48));
        scroll.addView(column); setContentView(scroll);
        label("TubeSaver",22,accent);
        label("Save a YouTube video",30,Color.WHITE);
        label("Paste a link or share a video from YouTube to TubeSaver.",16,Color.LTGRAY);
        link=new EditText(this); link.setHint("YouTube link"); link.setSingleLine(true);
        link.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_URI);
        column.addView(link);
        format=new Spinner(this);
        ArrayAdapter<String> adapter=new ArrayAdapter<>(this,android.R.layout.simple_spinner_item,
            new String[]{"MP4 • 720p","MP4 • 1080p","MP4 • 480p","MP4 • up to 4K","Audio • MP3","Audio • M4A"});
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        format.setAdapter(adapter); column.addView(format,-1,dp(76));
        save=new Button(this); save.setText("Download"); save.setAllCaps(false);
        GradientDrawable bg=new GradientDrawable(); bg.setColor(accent); bg.setCornerRadius(dp(28));
        save.setBackground(bg); save.setTextColor(Color.BLACK); column.addView(save,-1,dp(56));
        status=label("Files go to Downloads / TubeSaver",16,Color.LTGRAY);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        save.setOnClickListener(v->startDownload());
        accept(getIntent());
    }
    @Override protected void onNewIntent(Intent i){super.onNewIntent(i);accept(i);}
    private void accept(Intent i){
        if(Intent.ACTION_VIEW.equals(i.getAction()) && i.getData()!=null){
            String id=i.getData().getLastPathSegment();
            if(id!=null && id.matches("[A-Za-z0-9_-]{11}")){
                link.setText("https://www.youtube.com/watch?v="+id);
                String mode=i.getData().getQueryParameter("mode");
                if(mode!=null&&mode.matches("[0-5]"))format.setSelection(Integer.parseInt(mode));
            }
        }
        if(Intent.ACTION_SEND.equals(i.getAction()))link.setText(i.getStringExtra(Intent.EXTRA_TEXT));
    }
    private String videoId(){
        Matcher m=Pattern.compile("https?://[^\\s]+",Pattern.CASE_INSENSITIVE).matcher(link.getText());
        while(m.find()){
            Uri u=Uri.parse(m.group()); String h=u.getHost();
            if(h==null)continue;
            h=h.toLowerCase(Locale.ROOT).replaceFirst("^(www|m|music)\\.","");
            List<String> p=u.getPathSegments(); String id=null;
            if(h.equals("youtu.be")&&!p.isEmpty())id=p.get(0);
            if(h.equals("youtube.com")&&!p.isEmpty()){
                if(p.get(0).equals("watch"))id=u.getQueryParameter("v");
                else if(p.size()>1&&Arrays.asList("shorts","live","embed").contains(p.get(0)))id=p.get(1);
            }
            if(id!=null&&id.matches("[A-Za-z0-9_-]{11}"))return id;
        }
        return null;
    }
    private void report(String s){runOnUiThread(()->status.setText(s));}
    private void startDownload(){
        String id=videoId();
        if(id==null){report("Paste a YouTube video or Shorts link.");return;}
        int choice=format.getSelectedItemPosition();
        save.setEnabled(false);save.setAlpha(.6f);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        report("Preparing download… Keep TubeSaver open.");
        new Thread(()->{
            File tmp=new File(getCacheDir(),UUID.randomUUID().toString());
            try{
                if(!tmp.mkdir())throw new IOException("Cannot create temporary folder");
                YoutubeDL dl=YoutubeDL.INSTANCE;
                dl.init(getApplicationContext());FFmpeg.INSTANCE.init(getApplicationContext());
                YoutubeDLRequest r=new YoutubeDLRequest("https://www.youtube.com/watch?v="+id);
                r.addOption("--no-playlist");r.addOption("--no-mtime");r.addOption("--newline");
                r.addOption("-o",new File(tmp,"%(title).100B [%(id)s].%(ext)s").getPath());
                String ext=choice==4?"mp3":choice==5?"m4a":"mp4";
                if(choice>=4){r.addOption("-x");r.addOption("--audio-format",ext);}
                else{
                    int height=new int[]{720,1080,480,2160}[choice];
                    r.addOption("-f","bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b");
                    r.addOption("-S","res:"+height+",vcodec:h264");
                    r.addOption("--merge-output-format","mp4");r.addOption("--remux-video","mp4");
                }
                dl.execute(r,null,(pct,eta,line)->{
                    if(pct>=0)report("Downloading  "+Math.round(pct)+"%");return Unit.INSTANCE;
                });
                File[] files=tmp.listFiles(f->f.getName().endsWith("."+ext)&&f.length()>0);
                if(files==null||files.length!=1)throw new IOException("No completed file");
                publish(files[0],choice==4?"audio/mpeg":choice==5?"audio/mp4":"video/mp4");
                report("Saved in Downloads / TubeSaver\n"+files[0].getName());
            }catch(Exception e){
                String reason=String.valueOf(e.getMessage());
                report(reason.contains("403")?"YouTube refused the download. Try again later.":"Couldn’t save this video. Check your connection and available space, then retry.");
            }finally{
                File[] files=tmp.listFiles();if(files!=null)for(File f:files)f.delete();tmp.delete();
                runOnUiThread(()->{save.setEnabled(true);save.setAlpha(1);getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);});
            }
        }).start();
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
