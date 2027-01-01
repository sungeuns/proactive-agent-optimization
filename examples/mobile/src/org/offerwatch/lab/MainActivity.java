package org.offerwatch.lab;

import android.Manifest;
import android.app.Activity;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.InputFilter;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

public final class MainActivity extends Activity {
    private static final int INK=0xff123938, GREEN=0xff086653, TEXT=0xff415b59, BG=0xfff7f8f4;
    private final Handler main=new Handler(Looper.getMainLooper());
    private TextView status,evidence;
    private Button start,stop,scenario,submit;
    private EditText input;
    private LinearLayout layout;
    private boolean free=true;
    private String last="";
    private final Runnable tick=new Runnable(){
        public void run(){ refresh(); main.postDelayed(this,650); }
    };

    int px(int dp){return Math.round(dp*getResources().getDisplayMetrics().density);}
    GradientDrawable fill(int color) {
        GradientDrawable g=new GradientDrawable();
        g.setColor(color); g.setCornerRadius(px(12));return g;
    }
    void add(View v,int margin) {
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);
        lp.topMargin=px(margin);layout.addView(v,lp);
    }
    TextView label(String copy,int size,int margin,boolean bold) {
        TextView t=new TextView(this);
        t.setText(copy);t.setTextColor(bold?INK:TEXT);t.setTextSize(size);
        t.setLineSpacing(px(2),1);
        if (bold)t.setTypeface(Typeface.DEFAULT_BOLD);
        add(t,margin);return t;
    }
    Button button(String copy, boolean primary) {
        Button b=new Button(this);
        b.setText(copy);b.setAllCaps(false);b.setTextSize(16);
        b.setTypeface(Typeface.DEFAULT_BOLD);b.setMinHeight(px(48));
        b.setBackground(fill(primary?GREEN:0xffe3efe8));
        b.setTextColor(primary?Color.WHITE:GREEN);b.setElevation(0);
        b.setPadding(px(8),px(10),px(8),px(10));
        add(b,10);return b;
    }

    @Override protected void onCreate(Bundle state){
        super.onCreate(state);
        Wake.channel(this);
        free=Wake.data(this).getBoolean("free",true);
        ScrollView scroll=new ScrollView(this);
        scroll.setBackgroundColor(BG);scroll.setFillViewport(true);
        layout=new LinearLayout(this);layout.setOrientation(LinearLayout.VERTICAL);
        layout.setGravity(Gravity.TOP);layout.setPadding(px(21),px(19),px(21),px(30));
        scroll.addView(layout);
        scroll.setOnApplyWindowInsetsListener(new View.OnApplyWindowInsetsListener(){
            public WindowInsets onApplyWindowInsets(View v,WindowInsets w){
                if (Build.VERSION.SDK_INT>=35) v.setPadding(w.getSystemWindowInsetLeft(),w.getSystemWindowInsetTop(),
                    w.getSystemWindowInsetRight(),w.getSystemWindowInsetBottom());
                return w;
            }
        });
        setContentView(scroll);
        label("OfferWatch   /   ANDROID LAB",14,0,true).setTextColor(GREEN);
        label("배송비까지 10만 원 이하일 때",23,13,true);
        label("모의 조명 UTC 한 개에 save10을 적용합니다. 12초 후부터 1분간 알림 한 건만 허용합니다.",15,7,false);
        scenario=button("",false);
        scenario.setOnClickListener(new View.OnClickListener(){
            public void onClick(View v){ free=!free;refresh(); }
        });
        status=label("",16,14,true);status.setBackground(fill(0xffe7f1ed));
        status.setPadding(px(14),px(12),px(14),px(12));
        start=button("모의 알림 한 번 승인",true);
        start.setOnClickListener(new View.OnClickListener(){
            public void onClick(View v){
                if (Build.VERSION.SDK_INT>=33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=0) {
                    requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},1);
                    return;
                }
                Wake.arm(MainActivity.this,free);refresh();
            }
        });
        input=new EditText(this);input.setHint("알림 제목 끝의 두 자리 번호");
        input.setTextSize(16);input.setSingleLine(true);input.setSaveEnabled(false);
        input.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        input.setInputType(InputType.TYPE_CLASS_NUMBER);
        input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(2)});
        add(input,12);
        submit=button("번호 확인 · 한 번만",true);
        submit.setOnClickListener(new View.OnClickListener(){
            public void onClick(View v){
                String answer=input.getText().toString();
                if (answer.length()!=2){input.setError("숫자 두 자리를 입력하세요.");return;}
                Wake.check(MainActivity.this,answer);refresh();
            }
        });
        stop=button("승인 철회",false);
        stop.setOnClickListener(new View.OnClickListener(){
            public void onClick(View v){Wake.finish(MainActivity.this,"stopped");refresh();}
        });
        evidence=label("",14,14,false);
        label("알림 권한을 허용한 뒤 승인 버튼을 누르세요. 홈으로 나가도 됩니다. 알림이 보이면 안의 번호를 입력하세요. 운영체제가 늦게 깨우면 표시를 생략합니다.",14,10,false);
        label("기기 안에서만 실행합니다. 실제 주문과 외부 전송은 없습니다. 이번 기록은 다음 승인 때 지웁니다.",13,8,false);
    }
    @Override protected void onResume(){super.onResume();main.removeCallbacks(tick);tick.run();}
    @Override protected void onPause(){main.removeCallbacks(tick);super.onPause();}

    private void refresh(){
        Wake.expire(this);
        SharedPreferences p=Wake.data(this);
        String value=p.getString("state","new");
        boolean posted="posted".equals(value),busy=posted||"armed".equals(value);
        if (busy) free=p.getBoolean("free",false);
        scenario.setText(free?"무료 배송 · 눌러서 조건 변경":"배송비 15,000원 · 눌러서 조건 변경");
        scenario.setEnabled(!busy);
        scenario.setAlpha(busy?0.67f:1);
        start.setVisibility(busy?View.GONE:View.VISIBLE);
        stop.setVisibility(busy?View.VISIBLE:View.GONE);
        input.setVisibility(posted?View.VISIBLE:View.GONE);
        submit.setVisibility(posted?View.VISIBLE:View.GONE);
        if (!last.equals(value))input.setText("");
        last=value;
        String msg;
        switch(value){
            case "armed":msg="승인됨 · 기기 확인 대기 중";break;
            case "posted":msg="알림 요청 완료 · 남은 시간 "+Math.max(0,(p.getLong("end",0)-SystemClock.elapsedRealtime()+999)/1000)+"초";break;
            case "stopped":msg="철회됨 · 이 알림을 중단했습니다.";break;
            case "expired":msg="종료됨 · 확인 시간이 지났습니다.";break;
            case "declined":msg="105,000원 · 한도를 넘어 알리지 않았습니다.";break;
            case "correct":msg="제시간에 번호가 일치했습니다.";break;
            case "incorrect":msg="번호가 달라 실습을 마쳤습니다.";break;
            case "uncertain":msg="요청 결과 미확인 · 재발송하지 않습니다.";break;
            case "withheld":case "denied":msg="시간 또는 권한 부족으로 보류했습니다.";break;
            default:msg="아직 맡긴 알림이 없습니다.";
        }
        if (!Wake.allowed(this))msg+="\n기기의 알림 권한을 확인하세요.";
        if (Wake.boot(this)<0)msg+="\n이 기기에서 재시작 여부를 확인할 수 없습니다.";
        status.setText(msg);
        String proof=Wake.registered(this)?"시스템 목록에 등록됨 · 화면 표시는 미확인":"시스템 목록에 없음";
        for (String k:new String[]{"wake","send","answer"}) if (p.contains(k))
            proof+="\n"+(k.equals("wake")?"확인 시작":k.equals("send")?"표시 요청":"번호 입력")+"   +"+p.getLong(k,0)+" ms";
        evidence.setText(proof);
    }
}
