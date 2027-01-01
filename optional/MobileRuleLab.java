import org.offerwatch.lab.Rule;

/** Java 8 core boundary sweep. No Android runtime or device access. */
public final class MobileRuleLab {
    static long checks;
    static void equal(Object expected, Object actual) {
        if (!expected.equals(actual)) throw new AssertionError(expected+" != "+actual);
        ++checks;
    }
    public static void main(String[] args) {
        long start=123456789L, end=start+60000;
        for (int before=0;before<=1;before++) {
            for (int n=0;n<=150000;n++) {
                int expected = n<=90000 || (before==1 && n<=100000) ? 90000 : 105000;
                equal(expected, Rule.total(before==1,n,15000));
            }
        }
        for (int off=-12001;off<=60001;off++) {
            long t=start+off;
            for (int i=0;i<8;i++) {
                boolean same=(i&1)!=0, allowed=(i&2)!=0, free=(i&4)!=0;
                String verdict=!same||off < -12000||off >= 57800?"expired":off<0?"wait":
                        !allowed?"denied":free?"posting":"declined";
                equal(verdict,Rule.decide("armed",start,end,t,same,allowed,free?90000:105000));
            }
            equal(off>=0&&off<60000,Rule.accepts("posted",start,end,t,45,"45"));
        }
        for (int a=0;a<101;a++) for(int b=0;b<101;b++) {
            equal(a>=10&&a<100&&a==b,Rule.accepts("posted",start,end,start,a,Integer.toString(b)));
        }
        for (String s:new String[]{"posting","declined","expired","denied","new","stopped","incorrect","correct","posted","uncertain",null}) {
            equal("ignore",Rule.decide(s,start,end,start,true,true,90000));
            equal(false,Rule.accepts(s,start,end,start,45," 45"));
            if (!"posted".equals(s)) equal(false,Rule.accepts(s,start,end,start,45,"45"));
        }
        equal(false,Rule.accepts("posted",start,end,start,33,null));
        equal("expired",Rule.decide("armed",start,end+1,start,true,true,90000));
        equal("declined",Rule.decide("armed",start,end,start,true,true,100000));
        System.out.println(checks);
    }
}
