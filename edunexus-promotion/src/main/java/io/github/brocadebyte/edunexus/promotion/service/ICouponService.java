package io.github.brocadebyte.edunexus.promotion.service;

import com.baomidou.mybatisplus.extension.service.IService;
import io.github.brocadebyte.edunexus.common.domain.dto.PageDTO;
import io.github.brocadebyte.edunexus.promotion.domain.dto.CouponFormDTO;
import io.github.brocadebyte.edunexus.promotion.domain.dto.CouponIssueFormDTO;
import io.github.brocadebyte.edunexus.promotion.domain.po.Coupon;
import io.github.brocadebyte.edunexus.promotion.domain.query.CouponQuery;
import io.github.brocadebyte.edunexus.promotion.domain.vo.CouponDetailVO;
import io.github.brocadebyte.edunexus.promotion.domain.vo.CouponPageVO;
import io.github.brocadebyte.edunexus.promotion.domain.vo.CouponVO;

import java.util.List;

/**
 * <p>
 * 优惠券的规则信息 服务类
 * </p>
 *
 * @author 虎哥
 */
public interface ICouponService extends IService<Coupon> {

    void saveCoupon(CouponFormDTO dto);

    PageDTO<CouponPageVO> queryCouponByPage(CouponQuery query);

    void beginIssue(CouponIssueFormDTO dto);

    List<CouponVO> queryIssuingCoupons();

    void pauseIssue(Long id);

    void deleteById(Long id);

    CouponDetailVO queryCouponById(Long id);

    void beginIssueBatch(List<Coupon> coupons);
}
